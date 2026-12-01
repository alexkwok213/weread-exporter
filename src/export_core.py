#!/usr/bin/env python3
"""Export downloaded WeRead EPUB cache files; source files stay read-only."""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
from html.entities import name2codepoint
import json
import posixpath
from pathlib import Path, PurePosixPath
import re
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from image_match import assign_images, hint_geometry, image_dimensions
from platform_compat import aes_cbc, file_lock

BOOKS = {}
XHTML = 'http://www.w3.org/1999/xhtml'
OPF = 'http://www.idpf.org/2007/opf'
DC = 'http://purl.org/dc/elements/1.1/'
EPUB = 'http://www.idpf.org/2007/ops'
NCX = 'http://www.daisy.org/z3986/2005/ncx/'
ET.register_namespace('', XHTML)
ET.register_namespace('epub', EPUB)
ET.register_namespace('dc', DC)

def decode_file(blob, account):
    if not blob.startswith(b'WR721KEY'):
        return blob
    if len(blob) <= 32:
        raise ValueError('Truncated encrypted file')
    wrapped = base64.b64decode(blob[8:32], validate=True)
    seed = account.encode('ascii')
    if not seed:
        raise ValueError('Empty account identifier')
    material = (seed * ((32 + len(seed) - 1) // len(seed)))[:32]
    password = aes_cbc(wrapped, material[:16], material[16:32])
    if not password:
        raise ValueError('Empty book password')
    size = 32 if len(password) >= 32 else 24 if len(password) >= 24 else 16
    key = (password * ((size + len(password) - 1) // len(password)))[:size]
    return aes_cbc(blob[32:], key)

def write_image_cache(path, blob):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.', delete=False) as handle:
        handle.write(blob)
        temporary = Path(handle.name)
    # Windows refuses os.replace when another process created the same target
    # between our existence check and the rename. Treat that as a benign race.
    for attempt in range(10):
        try:
            if path.exists():
                temporary.unlink(missing_ok=True)
                return
            temporary.replace(path)
            return
        except OSError:
            if path.exists():
                temporary.unlink(missing_ok=True)
                return
            if attempt == 9:
                temporary.unlink(missing_ok=True)
                raise
            time.sleep(0.05 * (attempt + 1))

def image_type(blob):
    if blob.startswith(b'\xff\xd8'):
        return 'image/jpeg', '.jpg'
    if blob.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'image/png', '.png'
    if blob.startswith((b'GIF87a', b'GIF89a')):
        return 'image/gif', '.gif'
    if blob.startswith(b'RIFF') and blob[8:12] == b'WEBP':
        return 'image/webp', '.webp'
    raise ValueError('Unknown image format')

def xml(blob):
    return ET.tostring(blob, encoding='utf-8', xml_declaration=True)

def parse_xhtml(blob):
    """Normalize XHTML named entities and identical repeated data-* attributes."""
    text = blob.decode('utf-8')
    # XHTML named entities need numeric equivalents in a standalone XML parser.
    text = re.sub(r'<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|&([A-Za-z][A-Za-z0-9]*);',
                  lambda match: '&#' + str(name2codepoint[match[1]]) + ';'
                  if match[1] in name2codepoint else match[0], text)
    try:
        return ET.fromstring(text), 0
    except ET.ParseError as original_error:
        if 'duplicate attribute' not in str(original_error):
            raise
        line_offsets = [0]
        for line in text.splitlines(keepends=True):
            line_offsets.append(line_offsets[-1] + len(line))
        removals = []

        class DuplicateScanner(HTMLParser):
            def handle_starttag(self, tag, attrs):
                raw = self.get_starttag_text()
                start = re.match(r'<[A-Za-z_:][\w:.-]*', raw)
                if start is None:
                    return
                position = start.end()
                seen = {}
                line, column = self.getpos()
                offset = line_offsets[line - 1] + column
                pattern = re.compile(r'''\s+([A-Za-z_:][\w:.-]*)\s*=\s*("([^"]*)"|'([^']*)')''')
                while True:
                    match = pattern.match(raw, position)
                    if match is None:
                        break
                    name = match.group(1)
                    value = match.group(3) if match.group(3) is not None else match.group(4)
                    if name in seen and name.startswith('data-'):
                        if seen[name] != value:
                            raise ValueError('重复图片属性的值不一致：' + name)
                        removals.append((offset + match.start(), offset + match.end()))
                    else:
                        seen[name] = value
                    position = match.end()

            def handle_startendtag(self, tag, attrs):
                self.handle_starttag(tag, attrs)

        scanner = DuplicateScanner(convert_charrefs=False)
        scanner.feed(text)
        scanner.close()
        if not removals:
            raise original_error
        for start, end in sorted(removals, reverse=True):
            text = text[:start] + text[end:]
        return ET.fromstring(text), len(removals)

def find_books_root():
    library = Path.home() / 'Library/Containers/com.tencent.weread/Data/Library'
    matches = [p for p in library.glob('*/Books')
               if p.parent.name.isdigit() and any((p / i).is_dir() for i in BOOKS)]
    if len(matches) != 1:
        raise ValueError('Specify --books-root; could not identify one matching account')
    return matches[0]

def chapter_files(book):
    # Android WeRead keeps plaintext EPUB chapters in a '0' subfolder.
    return {path.relative_to(book).as_posix()
            for folder in (book, book / 'Text', book / '0')
            for path in folder.glob('*')
            if path.is_file() and path.suffix in ('.xhtml', '.html')}

def image_files(book):
    return [path for folder in book.iterdir()
            if folder.is_dir() and folder.name in ('Images', 'images')
            for path in folder.iterdir() if path.is_file()]

ANDROID_IMAGE_NAME = re.compile(r'^[0-9a-f]{64}(?:\.[01])?$')

def android_image_paths(book, docs):
    """Map image URL -> local file for Android books (empty for other caches).

    The Android cache stores in-book images under a server-assigned 64-hex
    resource id, so hashing the URL cannot find them. Pair them by the original
    pixel geometry carried in the markup, breaking equal-geometry ties with the
    order the files were unpacked.
    """
    if not any(ANDROID_IMAGE_NAME.match(path.name) for path in book.iterdir()
               if path.is_file()):
        return {}
    index = {}
    index_file = book / '_image_index.json'
    if index_file.is_file():
        try:
            index = json.loads(index_file.read_text('utf-8'))
        except (OSError, ValueError):
            index = {}
    candidates = []
    for path in book.iterdir():
        if not (path.is_file() and ANDROID_IMAGE_NAME.match(path.name)):
            continue
        with path.open('rb') as handle:
            head = handle.read(65536)
            size = image_dimensions(head)
            if not size:
                # JPEG headers can sit past the first block of a large file.
                size = image_dimensions(head + handle.read())
        if not size:
            continue
        entry = index.get(path.name) or {}
        try:
            modified = int(entry.get('mtime_ns') or path.stat().st_mtime_ns)
        except OSError:
            modified = 0
        candidates.append({'key': path.name, 'size': size,
                           'order': (modified, int(entry.get('inode') or 0),
                                     path.name)})
    candidates.sort(key=lambda item: item['order'])
    requests = []
    seen = set()
    for relative in sorted(docs):
        for node in docs[relative].iter():
            if node.tag.rsplit('}', 1)[-1] != 'img':
                continue
            url = node.get('src', '')
            if not url.startswith('https://') or url in seen:
                continue
            seen.add(url)
            requests.append({'key': url, 'size': hint_geometry(node.attrib)})
    if not requests or not candidates:
        return {}
    mapping = assign_images(requests, candidates)
    by_name = {item['key']: book / item['key'] for item in candidates}
    return {url: by_name[name] for url, name in mapping.items() if name in by_name}

def export_book(book_id, root, output, cache, fetch_missing=False):
    metadata = BOOKS[book_id]
    book = root / book_id
    account = root.parent.name
    hashes = {}
    resources = {}
    media = {}
    remote_images = {}
    misses = []
    docs = {}
    normalized_attributes = 0

    def read_source(path):
        if not path.is_relative_to(book):
            raise ValueError('Source path outside the selected book')
        blob = path.read_bytes()
        hashes[path] = hashlib.sha256(blob).hexdigest()
        return blob

    expected = [p for ch in metadata['chapters'] for p in ch['paths']]
    expected_files = {urllib.parse.unquote(p.split('#', 1)[0]) for p in expected}
    is_txt = metadata.get('format') == 'txt'
    actual = expected_files if is_txt else chapter_files(book)
    if expected_files != actual:
        raise ValueError('Chapter metadata and cache file set do not match')
    txt_chapters = {ch['paths'][0]: ch for ch in metadata['chapters']} if is_txt else {}

    for relative in sorted(actual):
        if is_txt:
            chapter = txt_chapters[relative]
            source = chapter['source']
            if not re.fullmatch(re.escape(book_id) + r'_\d+_o', source):
                raise ValueError('Invalid TXT chapter source')
            text = decode_file(read_source(book / source), account).decode('utf-8-sig')
            if not text.strip():
                raise ValueError('Empty TXT chapter: ' + source)
            doc = ET.Element('{' + XHTML + '}html', {'lang': 'zh-CN'})
            head = ET.SubElement(doc, '{' + XHTML + '}head')
            ET.SubElement(head, '{' + XHTML + '}title').text = chapter['title']
            body = ET.SubElement(doc, '{' + XHTML + '}body')
            ET.SubElement(body, '{' + XHTML + '}h1').text = chapter['title']
            ET.SubElement(body, '{' + XHTML + '}pre', {
                'style': 'white-space: pre-wrap; font-family: inherit;'
            }).text = text.replace('\r\n', '\n').replace('\r', '\n')
            normalized = 0
        else:
            plain = decode_file(read_source(book / relative), account)
            doc, normalized = parse_xhtml(plain)
        normalized_attributes += normalized
        if doc.tag != '{' + XHTML + '}html':
            raise ValueError('Invalid XHTML document: ' + relative)
        title = doc.find('{' + XHTML + '}head/{' + XHTML + '}title')
        if title is not None and not (title.text or '').strip():
            title.text = next(ch['title'] for ch in metadata['chapters']
                              if relative in [p.split('#', 1)[0] for p in ch['paths']])
        docs[relative] = doc
    for path in sorted(list((book / 'Styles').glob('*.css')) + list((book / 'css').glob('*.css'))
                       + list((book / 'wereadstyle').glob('*.css')) + list((book / '0').glob('*.css'))):
        plain = decode_file(read_source(path), account)
        plain.decode('utf-8')
        name = path.relative_to(book).as_posix()
        resources[name], media[name] = plain, 'text/css'
    image_cache = book / 'com.hackemist.SDWebImageCache.cachedImages'
    cached = {}
    # Mac caches use a 32-character MD5 prefix; Android stores 64-character
    # image hashes directly in the book folder. Index both without changing
    # existing Mac behaviour.
    for folder in (image_cache, book):
        for path in folder.glob('*'):
            if path.is_file():
                cached.setdefault(path.name[:32], path)
                if len(path.name) >= 64:
                    cached.setdefault(path.name[:64], path)

    # Android names in-book images with a server-assigned resource id, so no
    # hash of the URL can find them. Recover the URL -> file pairing from the
    # geometry hints in the chapter markup plus the unpack order of the files.
    android_local = android_image_paths(book, docs)

    def resolve_image(url, name=None):
        if url in remote_images:
            return remote_images[url]
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or parsed.hostname != 'res.weread.qq.com':
            raise ValueError('Unexpected image source')
        digest = hashlib.md5(url.encode('utf-8')).hexdigest()
        sha_digest = hashlib.sha256(url.encode('utf-8')).hexdigest()
        local = android_local.get(url) or cached.get(digest) or cached.get(sha_digest)
        cache_path = cache / book_id / digest
        if local:
            blob = read_source(local)
        elif cache_path.exists():
            blob = cache_path.read_bytes()
        elif fetch_missing:
            clean = re.sub(r'&x+$', '', url)
            # urllib works on both macOS and Windows; the old hard-coded curl
            # path made image download fail on Windows.
            request = urllib.request.Request(clean, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(request, timeout=30) as response:
                blob = response.read()
            image_type(blob)
            write_image_cache(cache_path, blob)
        else:
            misses.append(url)
            return None
        mime, suffix = image_type(blob)
        name = name or 'Images/' + digest + suffix
        resources[name], media[name] = blob, mime
        remote_images[url] = name
        return name

    for path in sorted(image_files(book)):
        if not path.is_file():
            continue
        plain = decode_file(read_source(path), account)
        name = path.relative_to(book).as_posix()
        # Some cache entries contain a CDN URL instead of image bytes.
        if plain.startswith(b'https://'):
            resolved = resolve_image(plain.decode('utf-8').strip(), name)
            if resolved:
                resources[name], media[name] = resources[resolved], media[resolved]
        else:
            mime, _ = image_type(plain)
            resources[name], media[name] = plain, mime

    # Preserve the original document structure and text; replace image URLs only.
    for relative, doc in docs.items():
        for node in doc.iter():
            if node.tag.rsplit('}', 1)[-1] == 'img':
                src = node.get('src', '')
                if src.startswith('https://'):
                    name = resolve_image(src)
                    if name:
                        node.set('src', posixpath.relpath(name, posixpath.dirname(relative) or '.'))
        resources[relative], media[relative] = xml(doc), 'application/xhtml+xml'
    if misses:
        raise ValueError(str(len(set(misses))) + ' images absent from local cache; '
                         'use --fetch-missing or provide --image-cache')

    # CSS already falls back to list-style-type when a marker image is absent.
    # Make that fallback explicit so missing decoration cannot block the book.
    normalized_missing_list_images = 0
    normalized_unused_css_rules = 0
    used_classes = {value for doc in docs.values() for node in doc.iter()
                    for value in node.get('class', '').split()}
    has_scripts = any(node.tag.rsplit('}', 1)[-1] == 'script'
                      for doc in docs.values() for node in doc.iter())
    for stylesheet_name in list(resources):
        if not stylesheet_name.endswith('.css'):
            continue

        def list_marker_fallback(match):
            nonlocal normalized_missing_list_images
            if not match.group('property'):
                return match[0]
            parsed = urllib.parse.urlsplit(match.group('link'))
            target = posixpath.normpath(posixpath.join(posixpath.dirname(stylesheet_name),
                                                       urllib.parse.unquote(parsed.path)))
            if parsed.scheme or parsed.netloc or not parsed.path or target in resources:
                return match[0]
            normalized_missing_list_images += 1
            return match.group('property') + 'none'

        css = resources[stylesheet_name].decode('utf-8')
        css = re.sub(r"""/\*[\s\S]*?\*/|(?P<property>(?<![\w-])list-style-image\s*:\s*)url\(\s*["']?(?P<link>[^)"']+?)["']?\s*\)""",
                     list_marker_fallback, css, flags=re.IGNORECASE)
        # Mask comments and quoted strings while preserving source offsets.
        masked = re.sub(r"""/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""",
                        lambda match: ' ' * len(match[0]), css)
        removals = []
        if not has_scripts:
            for rule in re.finditer(r'(?P<selector>[^{}]+)\{(?P<declarations>[^{}]*)\}', masked):
                selector = re.fullmatch(r'\s*\.([A-Za-z_][\w-]*)\s*', rule.group('selector'))
                if selector is None or selector[1] in used_classes:
                    continue
                declarations = css[rule.start('declarations'):rule.end('declarations')]
                links = re.findall(r"""url\(["']?([^\)"']+)""", declarations)
                for link in links:
                    parsed = urllib.parse.urlsplit(link.strip())
                    target = posixpath.normpath(posixpath.join(posixpath.dirname(stylesheet_name),
                                                               urllib.parse.unquote(parsed.path)))
                    if parsed.path and not parsed.scheme and not parsed.netloc and target not in resources:
                        removals.append((rule.start(), rule.end()))
                        break
        normalized_unused_css_rules += len(removals)
        for start, end in reversed(removals):
            css = css[:start] + css[end:]
        resources[stylesheet_name] = css.encode('utf-8')

    nav = ET.Element('{' + XHTML + '}html', {'lang': 'zh-CN'})
    head = ET.SubElement(nav, '{' + XHTML + '}head')
    ET.SubElement(head, '{' + XHTML + '}title').text = metadata['title'] + '目录'
    body = ET.SubElement(nav, '{' + XHTML + '}body')
    toc = ET.SubElement(body, '{' + XHTML + '}nav', {'{' + EPUB + '}type': 'toc', 'id': 'toc'})
    ET.SubElement(toc, '{' + XHTML + '}h1').text = '目录'
    top = ET.SubElement(toc, '{' + XHTML + '}ol')
    parent_item = None
    nested = None
    for chapter in metadata['chapters']:
        if chapter['level'] > 1 and parent_item is not None:
            if nested is None:
                nested = ET.SubElement(parent_item, '{' + XHTML + '}ol')
            item = ET.SubElement(nested, '{' + XHTML + '}li')
        else:
            item = ET.SubElement(top, '{' + XHTML + '}li')
            parent_item, nested = item, None
        ET.SubElement(item, '{' + XHTML + '}a', {'href': chapter['paths'][0]}).text = chapter['title']
    resources['nav.xhtml'], media['nav.xhtml'] = xml(nav), 'application/xhtml+xml'

    uid = 'urn:weread-cache:' + book_id
    ncx = ET.Element('{' + NCX + '}ncx', {'version': '2005-1'})
    nh = ET.SubElement(ncx, '{' + NCX + '}head')
    ET.SubElement(nh, '{' + NCX + '}meta', {'name': 'dtb:uid', 'content': uid})
    ET.SubElement(nh, '{' + NCX + '}meta', {'name': 'dtb:depth', 'content': '1'})
    dt = ET.SubElement(ncx, '{' + NCX + '}docTitle')
    ET.SubElement(dt, '{' + NCX + '}text').text = metadata['title']
    nm = ET.SubElement(ncx, '{' + NCX + '}navMap')
    for index, chapter in enumerate(metadata['chapters'], 1):
        point = ET.SubElement(nm, '{' + NCX + '}navPoint', {'id': 'n'+str(index), 'playOrder': str(index)})
        label = ET.SubElement(point, '{' + NCX + '}navLabel')
        ET.SubElement(label, '{' + NCX + '}text').text = chapter['title']
        ET.SubElement(point, '{' + NCX + '}content', {'src': chapter['paths'][0]})
    resources['toc.ncx'], media['toc.ncx'] = xml(ncx), 'application/x-dtbncx+xml'

    cover_path = next((name for name in ('Text/cover.xhtml', 'cover.xhtml',
                       'Text/coverpage.html', 'coverpage.html', 'Text/cover.html', 'cover.html')
                       if name in docs), None)
    cover_doc = docs.get(cover_path)
    cover_image = None
    if cover_doc is not None:
        cover_node = next((e for e in cover_doc.iter() if e.tag.rsplit('}', 1)[-1] == 'img'), None)
        if cover_node is not None:
            cover_image = posixpath.normpath(posixpath.join(posixpath.dirname(cover_path), cover_node.get('src', '')))
    package = ET.Element('{' + OPF + '}package', {'version': '3.0', 'unique-identifier': 'book-id'})
    md = ET.SubElement(package, '{' + OPF + '}metadata')
    ET.SubElement(md, '{' + DC + '}identifier', {'id': 'book-id'}).text = uid
    ET.SubElement(md, '{' + DC + '}title').text = metadata['title']
    ET.SubElement(md, '{' + DC + '}creator').text = metadata['author']
    ET.SubElement(md, '{' + DC + '}language').text = 'zh-CN'
    if metadata['publisher']:
        ET.SubElement(md, '{' + DC + '}publisher').text = metadata['publisher']
    ET.SubElement(md, '{' + OPF + '}meta', {'property': 'dcterms:modified'}).text = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    manifest = ET.SubElement(package, '{' + OPF + '}manifest')
    ids = {}
    for i, name in enumerate(resources):
        item_id = 'resource-' + str(i)
        ids[name] = item_id
        attrs = {'id': item_id, 'href': name, 'media-type': media[name]}
        if name == 'nav.xhtml':
            attrs['properties'] = 'nav'
        elif name == cover_image:
            attrs['properties'] = 'cover-image'
        ET.SubElement(manifest, '{' + OPF + '}item', attrs)
    spine = ET.SubElement(package, '{' + OPF + '}spine', {'toc': ids['toc.ncx']})
    for relative in expected:
        ET.SubElement(spine, '{' + OPF + '}itemref', {'idref': ids[relative.split('#',1)[0]]})
    resources['content.opf'] = xml(package)
    container = ET.Element('container', {'version': '1.0', 'xmlns': 'urn:oasis:names:tc:opendocument:xmlns:container'})
    rootfiles = ET.SubElement(container, 'rootfiles')
    ET.SubElement(rootfiles, 'rootfile', {'full-path': 'OEBPS/content.opf', 'media-type': 'application/oebps-package+xml'})

    output.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix='.' + book_id + '.', suffix='.epub.tmp',
                                     dir=output, delete=False) as handle:
        temporary = Path(handle.name)
    with zipfile.ZipFile(temporary, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr('mimetype', 'application/epub+zip', compress_type=zipfile.ZIP_STORED)
        archive.writestr('META-INF/container.xml', xml(container))
        for name, blob in resources.items():
            archive.writestr('OEBPS/' + name, blob)
    # Structural and local resource checks before publishing the result.
    with zipfile.ZipFile(temporary) as archive:
        if archive.testzip() is not None:
            raise ValueError('Corrupt EPUB ZIP')
        names = set(archive.namelist())
        for name, blob in resources.items():
            if name.endswith(('.xhtml', '.html', '.opf', '.ncx')):
                document = ET.fromstring(blob)
                for node in document.iter():
                    for attribute in ('src', 'href'):
                        link = node.get(attribute, '')
                        parsed = urllib.parse.urlsplit(link)
                        if not link or parsed.scheme or not parsed.path:
                            continue
                        target = posixpath.normpath(posixpath.join('OEBPS', posixpath.dirname(name), urllib.parse.unquote(parsed.path)))
                        if target not in names:
                            raise ValueError('Missing resource: ' + target)
        for name, blob in resources.items():
            if name.endswith('.css'):
                for link in re.findall(r'url\([\"\']?([^\)\"\']+)', blob.decode('utf-8')):
                    parsed = urllib.parse.urlsplit(link)
                    if parsed.scheme or not parsed.path:
                        raise ValueError('Unsupported stylesheet image source')
                    target = posixpath.normpath(posixpath.join('OEBPS', posixpath.dirname(name), urllib.parse.unquote(parsed.path)))
                    if target not in names:
                        raise ValueError('Missing stylesheet resource: ' + target)
    if any(hashlib.sha256(p.read_bytes()).hexdigest() != digest for p, digest in hashes.items()):
        raise ValueError('A source file changed during export')
    with file_lock(output / '.publish.lock'):
        safe_title = re.sub(r'[/:\\\x00-\x1f]', '_', metadata['title']).strip(' .') or book_id
        filename = output / (safe_title + '.epub')
        if filename.exists():
            filename = output / (safe_title + '（' + book_id + '）.epub')
        if filename.exists():
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
            filename = output / (safe_title + '（' + book_id + '，' + stamp + '）.epub')
            number = 2
            while filename.exists():
                filename = output / (safe_title + '（' + book_id + '，' + stamp + '-' + str(number) + '）.epub')
                number += 1
        temporary.replace(filename)
    body_characters = 0
    for doc in docs.values():
        for node in doc.iter():
            if node.tag == '{' + XHTML + '}body':
                body_characters += len(''.join(node.itertext()).strip())
    return {'book_id': book_id, 'title': metadata['title'], 'author': metadata['author'],
            'epub': str(filename.resolve()), 'cached_xhtml_files': len(docs),
            'toc_entries': len(metadata['chapters']), 'body_characters': body_characters,
            'embedded_images': sum(t.startswith('image/') for t in media.values()),
            'missing_images': 0, 'source_files_verified_unchanged': len(hashes),
            'normalized_duplicate_attributes': normalized_attributes,
            'normalized_missing_list_images': normalized_missing_list_images,
            'normalized_unused_css_rules': normalized_unused_css_rules,
            'epub_sha256': hashlib.sha256(filename.read_bytes()).hexdigest()}
