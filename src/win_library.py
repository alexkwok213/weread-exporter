"""Read and decrypt the local Androws book cache without mounting the disk."""
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import hashlib
import io
from itertools import chain
import json
from pathlib import Path
import posixpath
import re
import sqlite3
import stat
import tempfile
import time
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
from urllib.error import HTTPError
from zipfile import ZipFile, BadZipFile

from dissect.hypervisor.disk.vhd import VHD
from ebooklib import epub
from ext4 import Volume
from ext4.enum import EXT4_FT
from lxml import etree

from text_export import FORMATS, write_text_book
from win_cache import cache_candidates, default_installations, registered_installations
from win_crypto import decode_package
from win_state import save_state
from xhtml_compat import EPUB_COVER_STYLE, parse_xhtml

DATABASES = '/data/com.tencent.weread/databases'
COVER_PAGES = ('cover.xhtml', 'cover.html', 'coverpage.html', 'coverpage.xhtml',
               'frontcover.xhtml', 'frontcover.html')
_catalogue_cache = {}


class CatalogueUpdating(sqlite3.DatabaseError):
    """The live catalogue could not provide a coherent snapshot yet."""


class CacheNotFound(FileNotFoundError):
    """No usable WeRead cache was found in the requested locations."""


def find_disk(preferred=None):
    if preferred is None:
        installed, roots = registered_installations()
        candidates = cache_candidates(chain(roots, default_installations()))
    else:
        installed, candidates = False, (Path(preferred),)

    permission_error = invalid_disk = empty_cache = None
    for path in dict.fromkeys(candidates):
        try:
            if not stat.S_ISREG(path.stat().st_mode):
                continue
        except PermissionError as exc:
            permission_error = exc
            continue
        except (OSError, ValueError):
            continue
        try:
            with library(path) as volume:
                accounts = entries(volume, DATABASES)
                if preferred is not None or any(
                        uid.isdigit() and {'books', 'WRReader'}.issubset(entries(volume, f'{DATABASES}/{uid}'))
                        for uid in accounts):
                    return path
                if empty_cache is None:
                    empty_cache = path
        except PermissionError as exc:
            permission_error = exc
        except Exception as exc:
            # Disk and filesystem parsers can reject a stale or unrelated image.
            invalid_disk = exc

    if permission_error is not None:
        raise permission_error
    if empty_cache is not None:
        return empty_cache
    if preferred is not None:
        message = ('所选文件里没有可读取的微信读书缓存，请选择应用宝的 data.vhd。' if invalid_disk else
                   '找不到指定的缓存文件，请重新选择 data.vhd。')
    elif installed:
        message = '已检测到微信读书的安装记录。请在应用宝中打开微信读书并下载书籍，或选择已有缓存文件。'
    else:
        message = '未找到微信读书缓存。请在应用宝中安装微信读书并下载书籍，或选择已有缓存文件。'
    raise CacheNotFound(message) from invalid_disk


@contextmanager
def library(disk_path=None):
    path = Path(disk_path) if disk_path is not None else find_disk()
    with path.open('rb') as disk, io.BufferedReader(VHD(disk)) as stream:
        yield Volume(stream, offset=0)


def entries(volume, path):
    return [item.name_str for item, _ in volume.inode_at(path).opendir()
            if item.name_str not in ('.', '..')]


def read(volume, path):
    with volume.inode_at(path).open() as source:
        return source.read()


@dataclass
class Book:
    root: str
    title: str
    author: str
    chapters: list
    issue: str
    fingerprint: str = ''
    downloaded: int = 0
    expected: int = 0
    exported: bool = False
    epub: str = ''
    source_cached: bool = True
    format: str = 'epub'
    cover: str = ''
    warnings: list = field(default_factory=list)
    export_path: str = ''
    cached_at: int = 0
    exported_at: float = 0

    @property
    def id(self):
        parts = self.root.rstrip('/').split('/')
        return parts[-4] + ':' + parts[-2]

    @property
    def ready(self):
        return not self.issue

    @property
    def output_file(self):
        return self.export_path or self.epub

    def set_export(self, path, *, exported_at=0):
        path = str(path)
        self.exported = bool(path)
        self.epub, self.export_path = (path, '') if path.lower().endswith('.epub') else ('', path)
        self.exported_at = 0
        if path:
            try:
                self.exported_at = exported_at or Path(path).stat().st_mtime
            except OSError:
                pass

    def export_record(self):
        record = asdict(self)
        if not self.export_path:
            record.pop('export_path')
        return record


def local_path(folder, ref):
    path = posixpath.normpath(posixpath.join(folder, unquote(ref)))
    if path.startswith(('/', '../')) or path in ('..', '.') or ':' in path or '\\' in path:
        raise ValueError('书内文件路径无效 ' + ref)
    return path


def archives(volume, folder):
    # The directory already has inode numbers. Avoid resolving each chapter
    # symlink and rescanning the directory to find its archive.
    items = [(item.name_str, item.inode) for item, kind in volume.inode_at(folder).opendir()
             if kind in (EXT4_FT.REG_FILE, EXT4_FT.UNKNOWN) and item.name_str.endswith('.res')]
    for name, number in sorted(items):
        inode = volume.inodes[number]
        if stat.S_ISREG(inode.i_mode):
            with inode.open() as source:
                yield name, source.read()


class BookFiles:
    def __init__(self, volume, root, decode=True):
        self.volume, self.root = volume, root
        self.decoded = {}
        self.packages = []
        self.digest = hashlib.sha256()
        folder = root.removesuffix('/0/')
        account = root.rstrip('/').split('/')[-4]
        for name, blob in archives(volume, folder):
            self.digest.update(name.encode() + hashlib.sha256(blob).digest())
            self.packages.append((blob, account))
        if decode:
            self.decode()

    def decode(self):
        for blob, account in self.packages:
            for member, data in decode_package(blob, account).items():
                relative = local_path('', member)
                if relative == 'info.txt':
                    continue  # Each segment has its own chapter metadata.
                if relative in self.decoded and self.decoded[relative] != data:
                    raise ValueError('分段包文件版本不一致 ' + relative)
                self.decoded[relative] = data
        self.packages.clear()

    def get(self, path):
        self.decode()
        if path in self.decoded:
            return self.decoded[path]
        return read(self.volume, self.root + path)


def content_fingerprint(source, book):
    digest = hashlib.sha256(source.digest.digest())
    for path in sorted({p for _, files in book.chapters for p in files}):
        digest.update(path.encode() + hashlib.sha256(source.get(path)).digest())
    digest.update(json.dumps([book.title, book.author, book.chapters, book.issue], ensure_ascii=False).encode())
    return digest.hexdigest()


def catalogue(volume, account, db, book_ids=None):
    folder = account + '/books'
    for entry, _ in volume.inode_at(folder).opendir():
        bid = entry.name_str
        if not re.fullmatch(r'[\w-]+', bid) or (book_ids is not None and bid not in book_ids):
            continue
        row = db.execute('SELECT title,author,COALESCE(chapterSize,lastChapterIdx),format,offlineStatus,cover FROM Book WHERE bookId=?', (bid,)).fetchone()
        if not row:
            continue
        try:
            book = inspect_book(volume, folder, bid, row, db)
        except (ValueError, TypeError, OSError, RuntimeError, BadZipFile) as exc:
            issue = '缓存读取失败 ' + str(exc)
            fingerprint = hashlib.sha256((bid + issue).encode()).hexdigest()
            book = Book(folder + '/' + bid + '/0/', row[0] or bid, row[1] or '',
                        [], issue, fingerprint, format=row[3] or '', cover=row[5] or '')
        try:
            book.cached_at = volume.inodes[entry.inode].i_crtime
        except (OSError, RuntimeError, ValueError):
            pass  # A missing creation time only affects the sort position.
        yield book


def inspect_book(volume, folder, bid, row, db):
    title, author, total, kind, offline, cover = row
    root = folder + '/' + bid + '/0/'
    chapters = []
    issue = ''
    found, expected = 0, 0
    digest = hashlib.sha256()
    cache_key = None
    if kind not in ('epub', 'txt'):
        issue = '未支持的格式 ' + str(kind)
    else:
        for name, files, uid in db.execute('SELECT title,files,chapterUid FROM Chapter WHERE bookId=? ORDER BY chapterIdx', (bid,)):
            paths = ([f'{bid}_{uid}_o'] if kind == 'txt' else
                     [local_path('', f) for f in json.loads(files or '[]')])
            chapters.append((name or '正文', paths))
        if not chapters or (total and len(chapters) != total) or any(not paths for _, paths in chapters):
            issue = '章节索引不完整'
        else:
            paths = {f for _, files in chapters for f in files}
            expected = len(paths)
            found = 0
            try:
                source = BookFiles(volume, root, decode=False)
                metadata = json.dumps([root, row, chapters], ensure_ascii=False).encode()
                cache_key = hashlib.sha256(source.digest.digest() + metadata).hexdigest()
                cached = _catalogue_cache.get(cache_key)
                if cached is not None:
                    return Book(root, title or bid, author or '', chapters, '', cached, expected, expected,
                                format=kind, cover=cover or '')
                digest.update(source.digest.digest())
                for path in sorted(paths):
                    try:
                        blob = source.get(path)
                        if blob:
                            found += 1
                        digest.update(path.encode() + hashlib.sha256(blob).digest())
                    except FileNotFoundError:
                        pass
                if found < len(paths):
                    state = '已离线' if offline == 2 else '缓存不完整'
                    issue = f'{state} · 可读正文 {found}/{len(paths)}，无法整本导出'
            except (ValueError, RuntimeError, BadZipFile) as exc:
                issue = '缓存校验失败 ' + str(exc)
    digest.update(json.dumps([title or bid, author or '', chapters, issue], ensure_ascii=False).encode())
    book = Book(root, title or bid, author or '', chapters, issue,
                digest.hexdigest(), found, expected, format=kind, cover=cover or '')
    # Reuse only fully verified encrypted chapters. Every scan still hashes the
    # actual archive bytes and catalogue metadata, and export verifies again.
    if book.ready and cache_key is not None and paths <= source.decoded.keys():
        _catalogue_cache[cache_key] = book.fingerprint
        if len(_catalogue_cache) > 512:
            _catalogue_cache.pop(next(iter(_catalogue_cache)), None)
    return book


@contextmanager
def catalogue_snapshot(account, disk_path=None):
    last_error = None
    for attempt in range(4):
        with tempfile.TemporaryDirectory(prefix='weread-catalog-') as tmp:
            try:
                with library(disk_path) as volume:
                    available = entries(volume, account)
                    main = read(volume, account + '/WRReader')
                    (Path(tmp) / 'WRReader').write_bytes(main)
                    if 'WRReader-wal' in available:
                        (Path(tmp) / 'WRReader-wal').write_bytes(read(volume, account + '/WRReader-wal'))
            except PermissionError:
                raise
            except OSError as exc:
                last_error = exc
            else:
                # Retry WAL recovery before using a checkpoint that can omit recent downloads.
                for checkpoint_only in ((False, True) if attempt == 3 else (False,)):
                    db = None
                    try:
                        if checkpoint_only:
                            path = Path(tmp) / 'checkpoint.db'
                            path.write_bytes(main)
                            db = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
                        else:
                            db = sqlite3.connect(Path(tmp) / 'WRReader')
                        # The client's FTS tables use its private "tag"
                        # tokenizer. Check the catalogue tables we actually use.
                        for table in ('Book', 'Chapter'):
                            if db.execute('PRAGMA quick_check(' + table + ')').fetchone()[0] != 'ok':
                                raise sqlite3.DatabaseError('目录快照校验失败')
                    except (OSError, sqlite3.DatabaseError) as exc:
                        last_error = exc
                        if db is not None:
                            db.close()
                        continue
                    try:
                        yield db
                    finally:
                        db.close()
                    return
        if attempt < 3:
            time.sleep(0.25 * (attempt + 1))
    raise CatalogueUpdating('微信读书目录正在更新，请稍后刷新') from last_error


def scan(book_ids=None, *, cache_file=None, cache_path=None):
    if cache_file is not None and not _catalogue_cache:
        try:
            saved = json.loads(cache_file.read_text('utf-8'))
            if isinstance(saved, dict) and len(saved) <= 512:
                _catalogue_cache.update({k: v for k, v in saved.items()
                                         if isinstance(v, str) and re.fullmatch('[0-9a-f]{64}', v)})
        except (OSError, ValueError):
            pass
    before = _catalogue_cache.copy() if cache_file is not None else None
    books = []
    disk_path = find_disk(cache_path)
    with library(disk_path) as volume:
        for uid in entries(volume, DATABASES):
            if not uid.isdigit():
                continue
            account = DATABASES + '/' + uid
            selected = None if book_ids is None else {
                identity.split(':', 1)[1] for identity in book_ids if identity.startswith(uid + ':')}
            if selected == set():
                continue
            if 'books' not in entries(volume, account):
                continue
            # SQLite can replay the WAL on a validated temporary copy only.
            with catalogue_snapshot(account, disk_path) as db:
                books.extend(catalogue(volume, account, db, selected))
    if cache_file is not None and before != _catalogue_cache:
        try:
            save_state(cache_file, _catalogue_cache)
        except OSError:
            pass  # A missing cache only costs time. Scanning still succeeds.
    return sorted(books, key=lambda b: (bool(b.issue), b.title))


class Chapter(epub.EpubHtml):
    # Preserve the original XHTML head, inline formatting and namespaces.
    def get_content(self, default=None):
        return self.content


def cover_image(url):
    urls = [url]
    parsed = urlsplit(url)
    if parsed.hostname in ('wfqqreader-1252317822.image.myqcloud.com', 'cdn.weread.qq.com') and '/s_' in parsed.path:
        urls.insert(0, url.replace('/s_', '/t6_'))
    for candidate in urls:
        if urlsplit(candidate).scheme != 'https':
            raise ValueError('封面地址需要使用 HTTPS')
        try:
            with urlopen(candidate, timeout=15) as response:
                data = response.read()
            break
        except HTTPError as exc:
            if exc.code != 404 or candidate == urls[-1]:
                raise
    if data.startswith(b'\xff\xd8'):
        return data, '.jpg'
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        return data, '.png'
    raise ValueError('封面不是有效的 JPEG 或 PNG 图片')


def add_cover(result, book, pages):
    existing = None
    for path, page in pages.items():
        if posixpath.basename(path).lower() not in COVER_PAGES:
            continue
        dom = etree.fromstring(page.content)
        images = dom.xpath('//*[local-name()="img" or local-name()="image"]')
        if not images:
            continue
        image = images[0]
        attr = 'src' if etree.QName(image).localname == 'img' else next(
            (a for a in image.attrib if etree.QName(a).localname == 'href'), 'href')
        item = None
        if not book.cover:
            image_path = local_path(posixpath.dirname(path), urlsplit(image.get(attr, '')).path)
            item = result.get_item_with_href(image_path)
        existing = page, dom, image, attr, item
        break
    if book.cover:
        # Some cached EPUB cover pages contain a white placeholder. The catalogue
        # image is the cover displayed by WeRead and also covers TXT-only books.
        data, extension = cover_image(book.cover)
        name = '_weread/cover' + extension
        result.set_cover(name, data, create_page=False)
        if existing:
            page, dom, image, attr, _ = existing
            image.set(attr, posixpath.relpath(name, posixpath.dirname(page.file_name) or '.'))
        else:
            dom = etree.fromstring(
                b'<html xmlns="http://www.w3.org/1999/xhtml"><body><img/></body></html>')
            image = dom.find('.//{*}img')
            image.set('src', 'cover' + extension)
            image.set('alt', '封面')
            page = Chapter(uid='weread-cover-page', file_name='_weread/cover.xhtml', title='封面')
            result.add_item(page)
            result.spine.insert(0, page)
        result.guide.append({'type': 'cover', 'title': '封面', 'item': page})
    elif existing:
        page, dom, _, _, item = existing
        if item is not None and item.media_type.startswith('image/'):
            item.properties = ['cover-image']
            result.add_metadata(None, 'meta', '', {'name': 'cover', 'content': item.id})
            result.guide.append({'type': 'cover', 'title': '封面', 'item': page})
    else:
        return

    body = dom.find('{*}body')
    if (body is not None and not ''.join(body.itertext()).strip()
            and len(body.findall('.//{*}img')) + len(body.findall('.//{*}image')) == 1):
        namespace = etree.QName(dom).namespace
        prefix = '{' + namespace + '}' if namespace else ''
        # EPUB.js counts a bare, absolutely positioned image as an extra column.
        for child in body.findall('{*}img') + body.findall('{*}svg'):
            wrapper = etree.Element(prefix + 'div')
            body.replace(child, wrapper)
            wrapper.append(child)
        head = dom.find('{*}head')
        if head is None:
            head = etree.Element(prefix + 'head')
            dom.insert(0, head)
            etree.SubElement(head, prefix + 'title').text = '封面'
        etree.SubElement(head, prefix + 'style', type='text/css').text = EPUB_COVER_STYLE
    page.content = etree.tostring(dom, encoding='utf-8', xml_declaration=True)


def read_documents(book, source):
    documents = {}
    for title, files in book.chapters:
        for path in files:
            if path in documents:
                continue
            blob = source.get(path)
            if book.format == 'txt':
                text = blob.decode('utf-8-sig')
                if not text.strip():
                    raise ValueError('章节正文为空 ' + title)
                dom = etree.Element('{http://www.w3.org/1999/xhtml}html', nsmap={None: 'http://www.w3.org/1999/xhtml'})
                head = etree.SubElement(dom, 'head')
                etree.SubElement(head, 'title').text = title
                body = etree.SubElement(dom, 'body')
                etree.SubElement(body, 'h1').text = title
                etree.SubElement(body, 'pre', style='white-space: pre-wrap; font-family: inherit').text = text.replace('\r\n', '\n').replace('\r', '\n')
            else:
                try:
                    dom = etree.fromstring(blob, etree.XMLParser(resolve_entities=False, no_network=True))
                    if any(isinstance(node, etree._Entity) for node in dom.iter()):
                        normalized, _ = parse_xhtml(blob)
                        dom = etree.fromstring(ET.tostring(normalized, encoding='utf-8'))
                except etree.XMLSyntaxError:
                    normalized, _ = parse_xhtml(blob)
                    dom = etree.fromstring(ET.tostring(normalized, encoding='utf-8'))
            documents[path] = dom
    return documents


def make_epub(book, source, *, include_layout=True):
    if book.issue:
        raise ValueError(book.issue)
    result = epub.EpubBook()
    result.set_identifier('weread-' + book.root.split('/')[-3])
    result.set_title(book.title)
    result.set_language('zh-CN')
    result.add_author(book.author)
    assets = {}
    pages = {}

    def picture_type(data):
        for signature, media in ((b'\xff\xd8', 'image/jpeg'), (b'\x89PNG', 'image/png'),
                                  (b'GIF8', 'image/gif')):
            if data.startswith(signature):
                return media
        if data.startswith(b'RIFF') and data[8:12] == b'WEBP':
            return 'image/webp'
        return ''

    def fetch_picture(url):
        url = re.sub(r'&x+$', '', url)
        if not re.fullmatch(r'https://res\.weread\.qq\.com/wrepub/[\w.-]+', url):
            raise ValueError('不支持的外部资源 ' + url)
        with urlopen(url, timeout=15) as response:
            data = response.read()
        media = picture_type(data)
        if not media:
            raise ValueError('配图无效 ' + url)
        return data, media

    def resource(ref, folder):
        if ref.startswith(('data:', '#')):
            return ref
        url = urlsplit(ref)
        remote = bool(url.netloc or url.scheme)
        if remote:
            ref = re.sub(r'&x+$', '', ref)
            url = urlsplit(ref)
        key = ref if remote else local_path(folder, url.path)
        if key not in assets:
            media_type = ''
            if remote:
                data, media_type = fetch_picture(ref)
                target = 'pictures/' + posixpath.basename(url.path)
            else:
                target = key
                try:
                    data = source.get(key)
                except FileNotFoundError as missing:
                    if not key.endswith('.css'):
                        raise
                    try:
                        source.get('Text/ErrLossFileSourcePre.html')
                    except FileNotFoundError:
                        raise missing
                    data = b''
                    message = '原缓存缺少样式文件，已使用阅读器默认排版'
                    if message not in book.warnings:
                        book.warnings = book.warnings + [message]
                if data.startswith(b'https://'):
                    data, media_type = fetch_picture(data.decode('utf-8').strip())
            uid = 'asset%d' % len(assets)
            assets[key] = target
            if target.endswith('.css'):
                data = stylesheet(data.decode('utf-8-sig'), posixpath.dirname(target)).encode('utf-8')
            elif not media_type:
                media_type = picture_type(data)
            result.add_item(epub.EpubItem(uid=uid, file_name=target, media_type=media_type, content=data))
        suffix = '#' + url.fragment if url.fragment and not remote else ''
        return posixpath.relpath(assets[key], folder or '.') + suffix

    def stylesheet(css, folder):
        # A missing image in a simple class unused by every chapter is inert.
        # Keep complex selectors and scripted books strict, as in the Mac app.
        if not has_scripts:
            masked = re.sub(r"""/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'""",
                            lambda m: ' ' * len(m[0]), css)
            removals = []
            for rule in re.finditer(r'([^{}]+)\{([^{}]*)\}', masked):
                selector = re.fullmatch(r'\s*\.([A-Za-z_][\w-]*)\s*', rule[1])
                if selector is None or selector[1] in used_classes:
                    continue
                declarations = css[rule.start(2):rule.end(2)]
                for link in re.findall(r'''url\(\s*["']?([^)"']+?)\s*["']?\s*\)''', declarations):
                    url = urlsplit(link)
                    if not url.path or url.scheme or url.netloc:
                        continue
                    try:
                        source.get(local_path(folder, url.path))
                    except FileNotFoundError:
                        removals.append((rule.start(), rule.end()))
                        break
            for start, end in reversed(removals):
                css = css[:start] + css[end:]
        def css_url(match):
            prefix = match[1] or ''
            try:
                return prefix + 'url("' + resource(match[3], folder) + '")'
            except FileNotFoundError:
                if prefix:
                    return prefix + 'none'  # CSS falls back to list-style-type.
                raise
        css = re.sub(r'((?<![\w-])list-style-image\s*:\s*)?url\(\s*([\x22\x27]?)(.*?)\2\s*\)',
                     css_url, css, flags=re.IGNORECASE)
        return re.sub(r'(@import\s+)([\x22\x27])(.*?)\2',
                      lambda m: m[1] + '"' + resource(m[3], folder) + '"', css)

    def copyright_background(css, folder):
        def fallback(match):
            url = urlsplit(match[3])
            if url.scheme or url.netloc:
                return match[0]
            try:
                source.get(local_path(folder, url.path))
            except FileNotFoundError:
                message = '版权页背景引用失效，已使用默认背景'
                if message not in book.warnings:
                    book.warnings = book.warnings + [message]
                return match[1] + 'none'
            return match[0]
        return re.sub(r'((?<![\w-])background-image\s*:\s*)url\(\s*([\x22\x27]?)(.*?)\2\s*\)',
                      fallback, css, flags=re.IGNORECASE)

    documents = read_documents(book, source)
    used_classes = {value for dom in documents.values() for node in dom.iter()
                    if isinstance(node.tag, str)
                    for value in node.get('class', '').split()}
    has_scripts = any(isinstance(node.tag, str) and etree.QName(node).localname == 'script'
                      for dom in documents.values() for node in dom.iter())
    anchors = {}
    for path, dom in documents.items():
        for node in dom.iter():
            if not isinstance(node.tag, str):
                continue
            for value in (node.get('id'), node.get('name') if etree.QName(node).localname == 'a' else None):
                if value:
                    anchors.setdefault(value, set()).add(path)
    for title, files in book.chapters:
        for path in files:
            if path in pages:
                continue
            dom = documents[path]
            cover_node = None
            if book.cover and posixpath.basename(path).lower() in COVER_PAGES:
                cover_node = next((node for node in dom.iter() if isinstance(node.tag, str)
                                   and etree.QName(node).localname in ('img', 'image')), None)
            folder = posixpath.dirname(path)
            for node in dom.iter():
                if not isinstance(node.tag, str):
                    continue
                tag = etree.QName(node).localname
                if tag == 'a':
                    url = urlsplit(node.get('href', ''))
                    if not url.scheme and not url.netloc and url.fragment and (
                            not url.path or url.path.lower().endswith(('.html', '.xhtml', '.htm'))):
                        target = local_path(folder, url.path) if url.path else path
                        choices = anchors.get(unquote(url.fragment), set())
                        if target not in choices and len(choices) == 1:
                            target = posixpath.relpath(next(iter(choices)), folder or '.')
                            node.set('href', url._replace(path=target).geturl())
                if include_layout and 'style' in node.attrib:
                    style = node.get('style')
                    if tag == 'body' and posixpath.basename(path).lower() in ('copyright.xhtml', 'copyright.html'):
                        style = copyright_background(style, folder)
                    node.set('style', stylesheet(style, folder))
                if include_layout and tag == 'style' and node.text:
                    node.text = stylesheet(node.text, folder)
                if tag not in ('img', 'image', 'link'):
                    continue
                if tag == 'link' and not include_layout:
                    continue
                if node is cover_node:
                    continue  # add_cover replaces this image with the catalogue cover.
                attr = 'src' if tag == 'img' else 'href'
                if tag == 'image' and attr not in node.attrib:
                    attr = '{http://www.w3.org/1999/xlink}href'
                ref = node.get(attr)
                if not ref or ref.startswith('data:'):
                    continue
                node.set(attr, resource(ref, folder))
            target = path + '.xhtml' if book.format == 'txt' else path
            page = Chapter(uid='page%d' % len(pages), title=title, file_name=target, media_type='application/xhtml+xml',
                           content=etree.tostring(dom, encoding='utf-8', xml_declaration=True))
            result.add_item(page)
            pages[path] = page
        result.toc.append(epub.Link(pages[files[0]].file_name, title, 'toc%d' % len(result.toc)))
    result.spine = list(pages.values())
    add_cover(result, book, pages)
    result.add_item(epub.EpubNav())
    result.add_item(epub.EpubNcx())
    return result


def write_pdf(book, folder):
    from pdf_export import render_pdf

    paths = [page.file_name for page in book.spine]
    cover = next((entry['item'].file_name for entry in book.guide if entry['type'] == 'cover'), None)
    resources = {page.file_name: page.get_content() for page in book.spine}
    media = {}
    for item in book.get_items():
        if item.media_type.startswith('image/') or item.media_type == 'text/css':
            resources[item.file_name] = item.get_content()
            media[item.file_name] = item.media_type

    # EbookLib builds the navigation document only when writing an EPUB.
    nav = ET.fromstring('<html><body><h1>目录</h1><ol/></body></html>')
    listing = nav.find('body/ol')
    for link in book.toc:
        ET.SubElement(ET.SubElement(listing, 'li'), 'a', href=link.href).text = link.title
    resources['nav.xhtml'] = ET.tostring(nav, encoding='utf-8')
    paths.insert(1 if paths[0] == cover else 0, 'nav.xhtml')
    return render_pdf(folder, book.title, paths, resources, media, cover_page=cover)


def export(book, output, output_format='epub', *, cache_path=None):
    if output_format not in FORMATS:
        raise ValueError('不支持的导出格式')
    if book.issue:
        raise ValueError(book.issue)
    disk_path = find_disk(cache_path)
    with library(disk_path) as volume:
        source = BookFiles(volume, book.root)
        before = content_fingerprint(source, book)
        if book.fingerprint and before != book.fingerprint:
            raise ValueError('下载内容发生变化，请刷新后重试')
        if output_format == 'txt':
            documents = read_documents(book, source)
        else:
            result = make_epub(book, source, include_layout=output_format in ('epub', 'pdf'))
    with library(disk_path) as volume:
        if content_fingerprint(BookFiles(volume, book.root), book) != before:
            raise ValueError('下载内容发生变化，已取消本次导出，稍后将重试')
    if output_format == 'txt':
        titles = {paths[0]: title for title, paths in book.chapters}
        chapters = ((path, titles.get(path, ''), doc) for path, doc in documents.items())
        return write_text_book(output, book.title, book.author, chapters, {}, output_format)
    if output_format == 'markdown':
        titles = {link.href: link.title for link in result.toc}
        chapters = ((page.file_name, titles.get(page.file_name, ''), ET.fromstring(page.get_content()))
                    for page in result.spine)
        images = {item.file_name: (item.get_content(), item.media_type) for item in result.get_items()
                  if item.media_type.startswith('image/')}
        return write_text_book(output, book.title, book.author, chapters, images, output_format)
    output.mkdir(parents=True, exist_ok=True)
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', book.title)[:120].strip(' .') or '微信读书'
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        if output_format == 'pdf':
            draft = write_pdf(result, Path(tmp).resolve())
        else:
            draft = Path(tmp) / 'book.epub'
            with draft.open('wb') as stream:
                epub.write_epub(stream, result, {'raise_exceptions': True, 'epub3_pages': False})
            with ZipFile(draft) as z:
                if z.testzip() or not result.spine:
                    raise ValueError('EPUB 校验失败')
        target = output / (title + draft.suffix)
        i = 2
        while True:
            if not target.exists():
                try:
                    return draft.rename(target)
                except FileExistsError:
                    pass  # Another concurrent export used the same title.
            target = output / f'{title} ({i}){draft.suffix}'
            i += 1


def export_with_time(exporter, book, output, clock=time.time):
    path = exporter(book, output)
    return path, clock()


def export_all(books, output):
    saved, errors = [], []
    for book in books:
        if book.issue:
            continue
        try:
            saved.append(export(book, output))
        except Exception as exc:
            errors.append(f'《{book.title}》 {exc}')
    return saved, errors
