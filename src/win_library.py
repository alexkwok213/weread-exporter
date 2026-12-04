"""Read and decrypt the local Androws book cache without mounting the disk."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import io
import json
from pathlib import Path
import posixpath
import re
import sqlite3
import stat
import tempfile
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlsplit
from urllib.request import urlopen
from zipfile import ZipFile, BadZipFile

from dissect.hypervisor.disk.vhd import VHD
from ebooklib import epub
from ext4 import Volume
from lxml import etree

from win_crypto import decode_package
from xhtml_compat import parse_xhtml

DATABASES = '/data/com.tencent.weread/databases'


def find_disk():
    for letter in 'CDEFGHIJKLMNOPQRSTUVWXYZ':
        path = Path(letter + ':/Program Files/Tencent/Androws/Image/data.vhd')
        if path.is_file():
            return path
    raise FileNotFoundError('未找到应用宝 Androws 的 data.vhd')


@contextmanager
def library():
    with find_disk().open('rb') as disk, io.BufferedReader(VHD(disk)) as stream:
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


def local_path(folder, ref):
    path = posixpath.normpath(posixpath.join(folder, unquote(ref)))
    if path.startswith(('/', '../')) or path in ('..', '.') or ':' in path or '\\' in path:
        raise ValueError('书内文件路径无效 ' + ref)
    return path


class BookFiles:
    def __init__(self, volume, root):
        self.volume, self.root = volume, root
        self.decoded = {}
        folder = root.removesuffix('/0/')
        account = root.rstrip('/').split('/')[-4]
        for name in entries(volume, folder):
            path = folder + '/' + name
            # Individual chapter .res names are often symlinks to a multi-chapter
            # archive. Decode each regular archive once.
            if name.endswith('.res') and stat.S_ISREG(volume.inode_at(path).i_mode):
                for member, data in decode_package(read(volume, path), account).items():
                    relative = local_path('', member)
                    if relative == 'info.txt':
                        continue  # Each segment has its own chapter metadata.
                    if relative in self.decoded and self.decoded[relative] != data:
                        raise ValueError('分段包文件版本不一致 ' + relative)
                    self.decoded[relative] = data

    def get(self, path):
        if path in self.decoded:
            return self.decoded[path]
        return read(self.volume, self.root + path)


def catalogue(volume, account, db):
    folder = account + '/books'
    for bid in entries(volume, folder):
        if not re.fullmatch(r'[\w-]+', bid):
            continue
        row = db.execute('SELECT title,author,chapterSize,format,offlineStatus FROM Book WHERE bookId=?', (bid,)).fetchone()
        if not row:
            continue
        title, author, total, kind, offline = row
        root = folder + '/' + bid + '/0/'
        chapters = []
        issue = ''
        if kind != 'epub':
            issue = '未支持的格式 ' + str(kind)
            if not offline and entries(volume, folder + '/' + bid) == ['seg'] and not entries(volume, folder + '/' + bid + '/seg'):
                issue = '仅有目录，未发现离线正文'
        else:
            for name, files in db.execute('SELECT title,files FROM Chapter WHERE bookId=? ORDER BY chapterIdx', (bid,)):
                paths = [local_path('', f) for f in json.loads(files or '[]')]
                chapters.append((name or '正文', paths))
            if not chapters or (total and len(chapters) != total) or any(not paths for _, paths in chapters):
                issue = '章节索引不完整'
            else:
                paths = {f for _, files in chapters for f in files}
                found = 0
                try:
                    source = BookFiles(volume, root)
                    for path in paths:
                        try:
                            if source.get(path):
                                found += 1
                        except FileNotFoundError:
                            pass
                    if found < len(paths):
                        state = '已离线' if offline == 2 else '缓存不完整'
                        issue = f'{state} · 可读正文 {found}/{len(paths)}，无法整本导出'
                except (ValueError, RuntimeError, BadZipFile) as exc:
                    issue = '缓存校验失败 ' + str(exc)
        yield Book(root, title or bid, author or '', chapters, issue)


def scan():
    books = []
    with library() as volume:
        for uid in entries(volume, DATABASES):
            if not uid.isdigit():
                continue
            account = DATABASES + '/' + uid
            if 'books' not in entries(volume, account):
                continue
            # SQLite can replay the WAL on the temporary copy only.
            with tempfile.TemporaryDirectory() as tmp:
                for name in ('WRReader', 'WRReader-wal'):
                    if name in entries(volume, account):
                        (Path(tmp) / name).write_bytes(read(volume, account + '/' + name))
                with closing(sqlite3.connect(Path(tmp) / 'WRReader')) as db:
                    books.extend(catalogue(volume, account, db))
    return sorted(books, key=lambda b: (bool(b.issue), b.title))


class Chapter(epub.EpubHtml):
    # Preserve the original XHTML head, inline formatting and namespaces.
    def get_content(self, default=None):
        return self.content


def make_epub(volume, book):
    if book.issue:
        raise ValueError(book.issue)
    result = epub.EpubBook()
    result.set_identifier('weread-' + book.root.split('/')[-3])
    result.set_title(book.title)
    result.set_language('zh-CN')
    result.add_author(book.author)
    source = BookFiles(volume, book.root)
    assets = {}
    pages = {}

    def resource(ref, folder):
        if ref.startswith(('data:', '#')):
            return ref
        url = urlsplit(ref)
        remote = bool(url.netloc or url.scheme)
        key = ref if remote else local_path(folder, url.path)
        if key not in assets:
            if remote:
                if not re.fullmatch(r'https://res\.weread\.qq\.com/wrepub/[\w.-]+', ref):
                    raise ValueError('不支持的外部资源 ' + ref)
                with urlopen(ref, timeout=15) as response:
                    data = response.read()
                if not data.startswith((b'\xff\xd8', b'\x89PNG', b'GIF8', b'RIFF')):
                    raise ValueError('配图无效 ' + ref)
                target = 'pictures/' + posixpath.basename(url.path)
            else:
                target = key
                data = source.get(key)
            uid = 'asset%d' % len(assets)
            assets[key] = target
            if target.endswith('.css'):
                data = stylesheet(data.decode('utf-8-sig'), posixpath.dirname(target)).encode('utf-8')
            result.add_item(epub.EpubItem(uid=uid, file_name=target, content=data))
        suffix = '#' + url.fragment if url.fragment and not remote else ''
        return posixpath.relpath(assets[key], folder or '.') + suffix

    def stylesheet(css, folder):
        css = re.sub(r'url\(\s*([\x22\x27]?)(.*?)\1\s*\)',
                     lambda m: 'url("' + resource(m[2], folder) + '")', css)
        return re.sub(r'(@import\s+)([\x22\x27])(.*?)\2',
                      lambda m: m[1] + '"' + resource(m[3], folder) + '"', css)

    for title, files in book.chapters:
        for path in files:
            if path in pages:
                continue
            blob = source.get(path)
            try:
                dom = etree.fromstring(blob, etree.XMLParser(resolve_entities=False, no_network=True))
            except etree.XMLSyntaxError:
                normalized, _ = parse_xhtml(blob)
                dom = etree.fromstring(ET.tostring(normalized, encoding='utf-8'))
            folder = posixpath.dirname(path)
            for node in dom.iter():
                if not isinstance(node.tag, str):
                    continue
                tag = etree.QName(node).localname
                if 'style' in node.attrib:
                    node.set('style', stylesheet(node.get('style'), folder))
                if tag == 'style' and node.text:
                    node.text = stylesheet(node.text, folder)
                if tag not in ('img', 'image', 'link'):
                    continue
                attr = 'src' if tag == 'img' else 'href'
                if tag == 'image' and attr not in node.attrib:
                    attr = '{http://www.w3.org/1999/xlink}href'
                ref = node.get(attr)
                if not ref or ref.startswith('data:'):
                    continue
                node.set(attr, resource(ref, folder))
            page = Chapter(uid='page%d' % len(pages), title=title, file_name=path, media_type='application/xhtml+xml',
                           content=etree.tostring(dom, encoding='utf-8', xml_declaration=True))
            result.add_item(page)
            pages[path] = page
        result.toc.append(epub.Link(files[0], title, 'toc%d' % len(result.toc)))
    result.spine = list(pages.values())
    result.add_item(epub.EpubNav())
    result.add_item(epub.EpubNcx())
    return result


def export(book, output):
    with library() as volume:
        result = make_epub(volume, book)
    output.mkdir(parents=True, exist_ok=True)
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', book.title)[:120].strip(' .') or '微信读书'
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        draft = Path(tmp) / 'book.epub'
        with draft.open('wb') as stream:
            epub.write_epub(stream, result, {'raise_exceptions': True, 'epub3_pages': False})
        with ZipFile(draft) as z:
            if z.testzip() or not result.spine:
                raise ValueError('EPUB 校验失败')
        target = output / (title + '.epub')
        i = 2
        while target.exists():
            target = output / f'{title} ({i}).epub'
            i += 1
        return draft.rename(target)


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
