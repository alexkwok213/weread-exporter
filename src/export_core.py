#!/usr/bin/env python3
"""Export downloaded WeRead EPUB cache files on macOS; source files stay read-only."""
import argparse
import base64
from contextlib import contextmanager
import ctypes as C
from datetime import datetime, timezone
import hashlib
import fcntl
import json
import posixpath
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zipfile

from pdf_export import MAC_FORMATS, render_pdf
from text_export import write_text_book
from xhtml_compat import parse_xhtml

BOOKS = {}
XHTML = 'http://www.w3.org/1999/xhtml'
OPF = 'http://www.idpf.org/2007/opf'
DC = 'http://purl.org/dc/elements/1.1/'
EPUB = 'http://www.idpf.org/2007/ops'
NCX = 'http://www.daisy.org/z3986/2005/ncx/'
ET.register_namespace('', XHTML)
ET.register_namespace('epub', EPUB)
ET.register_namespace('dc', DC)

_crypto = C.CDLL('/usr/lib/system/libcommonCrypto.dylib')
_crypto.CCCrypt.argtypes = [C.c_uint, C.c_uint, C.c_uint, C.c_void_p,
    C.c_size_t, C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p,
    C.c_size_t, C.POINTER(C.c_size_t)]
_crypto.CCCrypt.restype = C.c_int

def aes_cbc(cipher, key, iv=None):
    if len(key) not in (16, 24, 32) or len(cipher) % 16:
        raise ValueError('Invalid AES input lengths')
    secret = C.create_string_buffer(key)
    source = C.create_string_buffer(cipher)
    ivbuf = C.create_string_buffer(iv) if iv is not None else None
    target = C.create_string_buffer(len(cipher) + 16)
    written = C.c_size_t()
    status = _crypto.CCCrypt(1, 0, 1, secret, len(key), ivbuf, source,
                             len(cipher), target, len(target), C.byref(written))
    if status:
        raise ValueError('AES decryption failed; account/cache may not match')
    return target.raw[:written.value]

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
    temporary.replace(path)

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

def find_books_root():
    library = Path.home() / 'Library/Containers/com.tencent.weread/Data/Library'
    matches = [p for p in library.glob('*/Books')
               if p.parent.name.isdigit() and any((p / i).is_dir() for i in BOOKS)]
    if len(matches) != 1:
        raise ValueError('Specify --books-root; could not identify one matching account')
    return matches[0]

def chapter_files(book):
    return {str(path.relative_to(book)) for folder in (book, book / 'Text')
            for path in folder.glob('*')
            if path.is_file() and path.suffix in ('.xhtml', '.html')}

def image_files(book):
    return [path for folder in book.iterdir()
            if folder.is_dir() and folder.name in ('Images', 'images')
            for path in folder.iterdir() if path.is_file()]

XLINK_HREF = '{http://www.w3.org/1999/xlink}href'
COVER_PAGES = {'cover.xhtml', 'cover.html', 'coverpage.xhtml', 'coverpage.html',
               'frontcover.xhtml', 'frontcover.html'}


def catalogue_cover(url, local_images, cache, fetch):
    if not isinstance(url, str) or not url:
        return None
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    hosts = {'res.weread.qq.com', 'cdn.weread.qq.com', 'wfqqreader-1252317822.image.myqcloud.com',
             'weread-1258476243.file.myqcloud.com', 'weread-picture-1258476243.file.myqcloud.com',
             'rescdn.qqmail.com'}
    if parsed.scheme != 'https' or parsed.hostname not in hosts or parsed.username or parsed.password:
        return None
    key = hashlib.md5(url.encode()).hexdigest()
    saved = cache / key
    path = local_images.get(key, saved)
    try:
        if path.is_file():
            content = path.read_bytes()
        elif fetch:
            content = subprocess.run(['/usr/bin/curl', '--fail', '--silent', '--show-error',
                                      '--connect-timeout', '4', '--max-time', '8',
                                      '--max-filesize', '12582912', '--', url],
                                     capture_output=True, check=True).stdout
        else:
            return None
        mime, suffix = image_type(content)
        if mime not in ('image/jpeg', 'image/png'):
            return None
        if not path.is_file():
            write_image_cache(saved, content)
        return content, mime, suffix
    except (OSError, ValueError, subprocess.CalledProcessError):
        # EPUB text remains exportable when the optional catalogue image is unavailable.
        return None


def tiny_png(content):
    return content.startswith(b'\x89PNG\r\n\x1a\n') and content[16:24] == b'\0\0\0\1' * 2


@contextmanager
def publish_lock(output):
    with (output / '.publish.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def publish_book(temporary, output, title, book_id, suffix):
    with publish_lock(output):
        safe_title = re.sub(r'[/:\\\x00-\x1f]', '_', title).strip(' .') or book_id
        filename = output / (safe_title + suffix)
        if filename.exists():
            filename = output / (safe_title + '（' + book_id + '）' + suffix)
        if filename.exists():
            stamp = datetime.now().strftime('%Y%m%d-%H%M%S')
            filename = output / (safe_title + '（' + book_id + '，' + stamp + '）' + suffix)
            number = 2
            while filename.exists():
                filename = output / (safe_title + '（' + book_id + '，' + stamp + '-' + str(number) + '）' + suffix)
                number += 1
        temporary.replace(filename)
    return filename


def export_book(book_id, root, output, cache, fetch_missing=False, output_format='epub', *, metadata=None):
    if output_format not in MAC_FORMATS:
        raise ValueError('不支持的导出格式')
    if metadata is None:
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

    def write_text():
        if any(hashlib.sha256(path.read_bytes()).hexdigest() != digest for path, digest in hashes.items()):
            raise ValueError('A source file changed during export')
        titles = {}
        for chapter in metadata['chapters']:
            path = urllib.parse.unquote(chapter['paths'][0].split('#', 1)[0])
            titles.setdefault(path, chapter['title'])
        ordered = dict.fromkeys(urllib.parse.unquote(path.split('#', 1)[0]) for path in expected)
        chapters = ((path, titles.get(path, ''), docs[path]) for path in ordered)
        images = {name: (resources[name], mime) for name, mime in media.items() if mime.startswith('image/')}
        target = write_text_book(output, metadata['title'], metadata['author'], chapters, images,
                                 output_format, publish_lock(output))
        return {'book_id': book_id, 'title': metadata['title'], 'author': metadata['author'],
                'epub': '', 'export_path': str(target.resolve()), 'cached_xhtml_files': len(docs),
                'toc_entries': len(metadata['chapters'])}

    if output_format == 'txt':
        return write_text()
    if output_format in ('epub', 'pdf'):
        for path in sorted(list((book / 'Styles').glob('*.css')) + list((book / 'css').glob('*.css'))
                           + list((book / 'wereadstyle').glob('*.css'))):
            plain = decode_file(read_source(path), account)
            plain.decode('utf-8')
            name = str(path.relative_to(book))
            resources[name], media[name] = plain, 'text/css'
    image_cache = book / 'com.hackemist.SDWebImageCache.cachedImages'
    cached = {p.name[:32]: p for p in image_cache.glob('*') if p.is_file()}

    def resolve_image(url, name=None):
        if url in remote_images:
            return remote_images[url]
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != 'https' or parsed.hostname != 'res.weread.qq.com':
            raise ValueError('Unexpected image source')
        digest = hashlib.md5(url.encode('utf-8')).hexdigest()
        local = cached.get(digest)
        cache_path = cache / book_id / digest
        if local:
            blob = read_source(local)
        elif cache_path.exists():
            blob = cache_path.read_bytes()
        elif fetch_missing:
            clean = re.sub(r'&x+$', '', url)
            response = subprocess.run(['/usr/bin/curl', '--fail', '--location',
                '--silent', '--show-error', '--connect-timeout', '8', '--max-time',
                '30', clean], capture_output=True, check=True)
            blob = response.stdout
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
        name = str(path.relative_to(book))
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
    if output_format == 'markdown':
        return write_text()

    # CSS already falls back to list-style-type when a marker image is absent.
    # Make that fallback explicit so missing decoration cannot block the book.
    normalized_missing_list_images = 0
    normalized_unused_css_rules = 0
    missing_page_backgrounds = 0
    used_classes = {value for doc in docs.values() for node in doc.iter()
                    for value in node.get('class', '').split()}
    has_scripts = any(node.tag.rsplit('}', 1)[-1] == 'script'
                      for doc in docs.values() for node in doc.iter())
    for stylesheet_name in list(resources):
        if not stylesheet_name.endswith('.css'):
            continue

        def missing_local_resource(link):
            parsed = urllib.parse.urlsplit(link.strip())
            target = posixpath.normpath(posixpath.join(posixpath.dirname(stylesheet_name),
                                                       urllib.parse.unquote(parsed.path)))
            return bool(parsed.path and not parsed.scheme and not parsed.netloc and target not in resources)

        def list_marker_fallback(match):
            nonlocal normalized_missing_list_images
            if not match.group('property') or not missing_local_resource(match.group('link')):
                return match[0]
            normalized_missing_list_images += 1
            return match.group('property') + 'none'

        css = resources[stylesheet_name].decode('utf-8')
        css = re.sub(r"""/\*[\s\S]*?\*/|(?P<property>(?<![\w-])list-style-image\s*:\s*)url\(\s*["']?(?P<link>[^)"']+?)["']?\s*\)""",
                     list_marker_fallback, css, flags=re.IGNORECASE)
        # Mask comments and quoted strings while preserving source offsets.
        masked = re.sub(r"""/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""",
                        lambda match: ' ' * len(match[0]), css)
        # The client emits a separate background-only stylesheet for page bodies.
        # A missing background can be omitted when every matched body still has text.
        page_classes = set()
        if posixpath.basename(stylesheet_name) == 'background_styles.css' and (
                '/* Background references for individual pages */' in css):
            other_classes = set()
            for doc in docs.values():
                for node in doc.iter():
                    classes = node.get('class', '').split()
                    if node.tag == '{' + XHTML + '}body' and ''.join(node.itertext()).strip():
                        page_classes.update(classes)
                    else:
                        other_classes.update(classes)
            page_classes.difference_update(other_classes)
        edits = []
        if not has_scripts:
            for rule in re.finditer(r'(?P<selector>[^{}]+)\{(?P<declarations>[^{}]*)\}', masked):
                selector = re.fullmatch(r'\s*\.([A-Za-z_][\w-]*)\s*', rule.group('selector'))
                if selector is None:
                    continue
                class_name = selector[1]
                start, end = rule.span('declarations')
                declarations = css[start:end]
                if class_name in page_classes and class_name.startswith('uid-'):
                    background = re.fullmatch(
                        r"""(\s*background-image\s*:\s*)url\(\s*["']?([^)"']+?)["']?\s*\)(\s*;?\s*)""",
                        declarations, re.IGNORECASE)
                    if background and missing_local_resource(background[2]):
                        edits.append((start, end, background[1] + 'none' + background[3]))
                        missing_page_backgrounds += 1
                        continue
                if class_name not in used_classes:
                    links = re.findall(r"""url\(["']?([^\)"']+)""", declarations)
                    if any(missing_local_resource(link) for link in links):
                        edits.append((rule.start(), rule.end(), ''))
                        normalized_unused_css_rules += 1
        for start, end, replacement in reversed(edits):
            css = css[:start] + replacement + css[end:]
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

    cover_image, cover_node, cover_page = None, None, None
    for path, doc in docs.items():
        if posixpath.basename(path).lower() not in COVER_PAGES:
            continue
        for node in doc.iter():
            if not isinstance(node.tag, str) or node.tag.rsplit('}', 1)[-1] not in ('img', 'image'):
                continue
            attr = next((attr for attr in ('src', 'href', XLINK_HREF) if attr in node.attrib), 'src')
            if cover_node is None:
                cover_node, cover_page, cover_attribute = node, path, attr
            ref = urllib.parse.urlsplit(node.get(attr, ''))
            target = posixpath.normpath(posixpath.join(posixpath.dirname(path), urllib.parse.unquote(ref.path)))
            if not ref.scheme and not ref.netloc and media.get(target, '').startswith('image/'):
                cover_image, cover_node, cover_page, cover_attribute = target, node, path, attr
                break
        if cover_image:
            break

    inserted_cover = None
    if not cover_image or tiny_png(resources[cover_image]):
        cover = catalogue_cover(metadata.get('cover_url'), cached, cache / book_id, fetch_missing)
        if cover:
            content, mime, suffix = cover
            cover_image = 'weread_exporter/cover' + suffix
            resources[cover_image], media[cover_image] = content, mime
            if cover_node is None:
                inserted_cover = 'weread_exporter/cover.xhtml'
                document = ET.Element('{' + XHTML + '}html')
                head = ET.SubElement(document, '{' + XHTML + '}head')
                ET.SubElement(head, '{' + XHTML + '}title').text = '封面'
                body = ET.SubElement(document, '{' + XHTML + '}body')
                cover_node = ET.SubElement(body, '{' + XHTML + '}img', {'alt': '封面'})
                cover_page, cover_attribute = inserted_cover, 'src'
            else:
                document = docs[cover_page]
            cover_node.set(cover_attribute, posixpath.relpath(cover_image, posixpath.dirname(cover_page) or '.'))
            resources[cover_page], media[cover_page] = xml(document), 'application/xhtml+xml'

    if output_format == 'pdf':
        paths = [urllib.parse.unquote(path.split('#', 1)[0]) for path in expected]
        if inserted_cover:
            paths.insert(0, inserted_cover)
        paths.insert(1 if paths[0] == cover_page else 0, 'nav.xhtml')
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.weread-pdf-', dir=output) as folder:
            pdf = render_pdf(Path(folder), metadata['title'], paths, resources, media, cover_page=cover_page)
            if any(hashlib.sha256(path.read_bytes()).hexdigest() != digest for path, digest in hashes.items()):
                raise ValueError('A source file changed during export')
            filename = publish_book(pdf, output, metadata['title'], book_id, '.pdf')
        return {'book_id': book_id, 'title': metadata['title'], 'author': metadata['author'],
                'epub': '', 'export_path': str(filename.resolve()), 'cached_xhtml_files': len(docs),
                'toc_entries': len(metadata['chapters']),
                'warning': '部分页面缺少背景图，已保留正文和可用配图。' if missing_page_backgrounds else ''}

    if cover_image:
        page = ET.fromstring(resources[cover_page])
        head, body = page.find('{*}head'), page.find('{*}body')
        if (head is not None and body is not None and not ''.join(body.itertext()).strip()
                and len(body.findall('.//{*}img')) + len(body.findall('.//{*}image')) == 1):
            ET.SubElement(head, '{' + XHTML + '}style', {'type': 'text/css'}).text = '''
html, body { height: 100%; margin: 0; padding: 0; }
body * { margin: 0; padding: 0; line-height: 0; }
body img, body svg {
    position: absolute; top: 0; left: 0; width: 100%; height: 100%;
    max-width: 100% !important; max-height: 100% !important; object-fit: contain;
}
'''
            resources[cover_page] = xml(page)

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
    if inserted_cover:
        ET.SubElement(spine, '{' + OPF + '}itemref', {'idref': ids[inserted_cover]})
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
    filename = publish_book(temporary, output, metadata['title'], book_id, '.epub')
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
            'warning': '部分页面缺少背景图，已保留正文和可用配图。' if missing_page_backgrounds else '',
            'epub_sha256': hashlib.sha256(filename.read_bytes()).hexdigest()}
