"""Render a local, searchable PDF from the book's prepared chapters and images."""
from base64 import b64decode
from secrets import token_urlsafe
from tempfile import TemporaryDirectory
from html import escape
import json
from mimetypes import guess_extension
import os
from pathlib import Path
import posixpath
import re
from select import select
import subprocess
import sys
from time import monotonic
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET

from text_export import FORMATS, tag

MAC_FORMATS = FORMATS
CHROME = 'Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
PDF_SPLIT_BYTES = 32 * 1024 * 1024
PDF_PART_SECTIONS = 400
PYPDF_WHEEL = Path(__file__).parent / "vendor/pypdf-7.3.0-py3-none-any.whl"
TAGS = frozenset('a b blockquote br caption code dd div dl dt em figure figcaption h1 h2 h3 h4 h5 '
                 'h6 hr i li nav ol p pre rp rt ruby s section small span strong sub sup table tbody '
                 'td th thead tr ul'.split())
SKIP = {'script', 'style', 'iframe', 'object', 'embed', 'template'}
XLINK = '{http://www.w3.org/1999/xlink}href'
PRINT_STYLE = '''
@page { size: A4; margin: 18mm 20mm; }
body { margin: 0; color: #171717; font: 11pt/1.65 "PingFang SC", "Microsoft YaHei", sans-serif; }
p { margin: .45em 0; orphans: 3; widows: 3; }
h1,h2,h3,h4,h5,h6 { line-height: 1.35; break-after: avoid; }
img { display: block; max-width: 100%; max-height: 175mm; width: auto; height: auto; margin: .7em auto; }
.cover { page: cover; break-after: page; }
.cover * { margin: 0; break-after: auto; }
.cover img { width: 100%; max-height: none; }
p:has(img), figure, tr { break-inside: avoid; }
pre { font: inherit; white-space: pre-wrap; overflow-wrap: anywhere; }
table { border-collapse: collapse; max-width: 100%; }
td,th { padding: .2em .4em; border: 1px solid #bbb; overflow-wrap: anywhere; }
a { color: inherit; }
'''


COVER_SCRIPT = '''window.addEventListener('load', () => {
    const cover = document.querySelector('.cover img');
    if (cover && cover.naturalWidth) {
        const width = 794; // A4 width at 96 dpi, rounded to avoid fractional page overflow.
        const height = Math.round(width * cover.naturalHeight / cover.naturalWidth);
        cover.style.height = `${height}px`;
        document.styleSheets[0].insertRule(`@page cover { size: ${width}px ${height}px; margin: 0; }`);
    }
});'''


# Source and packaged builds both use the same dependency without downloading at runtime.
if PYPDF_WHEEL.is_file():
    sys.path.insert(0, str(PYPDF_WHEEL))


def render_pdf(folder, title, paths, resources, media, *, cover_page=None):
    if sys.platform == 'win32':
        chrome = None
    else:
        chrome = next((base / CHROME for base in (Path('/'), Path.home()) if (base / CHROME).is_file()), None)
        if chrome is None:
            raise RuntimeError('PDF 导出需要 Google Chrome，请先将它安装到「应用程序」。')
    paths = list(dict.fromkeys(paths))
    anchors = {path: f'chapter-{index}' for index, path in enumerate(paths, 1)}
    image_urls = {}

    def reference(path, url):
        return posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(url.path))) if url.path else path

    def picture(path, source):
        url = urlsplit(source)
        if source.startswith('data:image/'):
            return source
        if url.scheme or url.netloc or not url.path:
            return ''
        target = reference(path, url)
        if target not in image_urls:
            mime = media.get(target, '')
            if not mime.startswith('image/'):
                raise ValueError('缺少 PDF 配图：' + target)
            images = folder / 'images'
            images.mkdir(exist_ok=True)
            filename = f'{len(image_urls) + 1}{guess_extension(mime) or ".img"}'
            (images / filename).write_bytes(resources[target])
            image_urls[target] = f'images/{filename}'
        return image_urls[target]

    def append(parent, node, path):
        name = tag(node)
        if name in SKIP:
            pass
        elif name in {'img', 'image'}:
            source = picture(path, node.get('src') or node.get('href') or node.get(XLINK) or '')
            if source:
                ET.SubElement(parent, 'img', {'src': source, 'alt': node.get('alt', '')})
        else:
            child = ET.SubElement(parent, name if name in TAGS else 'span')
            original_id = node.get('id') or (node.get('name') if name == 'a' else None)
            if original_id:
                child.set('id', anchors[path] + '-' + original_id)
            for attr in ('colspan', 'rowspan', 'start', 'value'):
                if (node.get(attr) or '').isdigit():
                    child.set(attr, node.get(attr))
            if name == 'a':
                url = urlsplit(node.get('href', ''))
                target = anchors.get(reference(path, url)) if not (url.scheme or url.netloc) else None
                if target:
                    child.set('href', '#' + target + ('-' + unquote(url.fragment) if url.fragment else ''))
            child.text = node.text
            for nested in node:
                append(child, nested, path)
        if node.tail:
            if len(parent):
                parent[-1].tail = (parent[-1].tail or '') + node.tail
            else:
                parent.text = (parent.text or '') + node.tail

    backgrounds = {}
    for css_path, mime in media.items():
        if mime != 'text/css' or posixpath.basename(css_path) != 'background_styles.css':
            continue
        for css_class, url in re.findall(
            r"""(?:body)?\.([\w-]+)\s*\{[^{}]*?background-image\s*:\s*url\(\s*['"]?([^'")]+)""",
            resources[css_path].decode('utf-8'), re.IGNORECASE
        ):
            backgrounds[css_class] = (css_path, url.strip())

    book = ET.Element('main')
    for path in paths:
        body = ET.fromstring(resources[path]).find('{*}body')
        if body is None:
            continue
        section = ET.SubElement(book, 'section', {'id': anchors[path]})
        section.text = body.text
        for css_class in body.get('class', '').split():
            if css_class in backgrounds:
                source = picture(*backgrounds[css_class])
                if source:
                    ET.SubElement(section, 'img', {'src': source, 'alt': ''})
        for node in body:
            append(section, node, path)
        if (path == paths[0] == cover_page and len(section.findall('.//img')) == 1
                and not ''.join(section.itertext()).strip()):
            section.set('class', 'cover')

    nonce = token_urlsafe()
    header = (
        '<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src file: data:; style-src \'unsafe-inline\'; script-src \'nonce-{nonce}\'">'
        f'<script nonce="{nonce}">{COVER_SCRIPT}</script>'
        f'<title>{escape(title)}</title><style>{PRINT_STYLE}</style><body>'
    ).encode()
    footer = b'</body></html>'
    markup = ET.tostring(book, method='html', encoding='utf-8')
    pdf = folder / 'book.pdf'
    try:
        if len(markup) > PDF_SPLIT_BYTES and len(book) > PDF_PART_SECTIONS:
            del markup
            parts = []
            for start in range(0, len(book), PDF_PART_SECTIONS):
                part = ET.Element('main')
                part.extend(book[start:start + PDF_PART_SECTIONS])
                document = folder / f'part-{start}.html'
                document.write_bytes(header + ET.tostring(part, method='html', encoding='utf-8') + footer)
                part_pdf = document.with_suffix('.pdf')
                print_pdf(chrome, document, part_pdf)
                parts.append(part_pdf)
            merge_pdf_parts(parts, pdf)
        else:
            document = folder / 'book.html'
            document.write_bytes(header + markup + footer)
            print_pdf(chrome, document, pdf)
    except subprocess.TimeoutExpired as error:
        minutes = error.timeout // 60
        raise RuntimeError(f'PDF 渲染超时（{minutes} 分钟）。请单独重试此书，或改用 EPUB。') from error
    with pdf.open('rb') as handle:
        if handle.read(5) == b'%PDF-':
            return pdf
    raise RuntimeError('浏览器生成的文件不是有效的 PDF。')


def print_windows_pdf(document, pdf):
    roots = [Path(os.environ[key]) for key in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')
             if os.environ.get(key)]
    browsers = ('Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe')
    installed = [root / name for name in browsers for root in roots if (root / name).is_file()]
    if not installed:
        raise RuntimeError('PDF 导出需要 Microsoft Edge 或 Google Chrome，请先安装其中一个浏览器。')
    for browser in installed:
        with TemporaryDirectory(ignore_cleanup_errors=True) as profile:
            try:
                subprocess.run([str(browser), '--headless', '--no-first-run', '--disable-background-networking',
                                f'--user-data-dir={profile}', '--no-pdf-header-footer', f'--print-to-pdf={pdf}',
                                document.as_uri()], timeout=300, check=True, creationflags=subprocess.CREATE_NO_WINDOW,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                with pdf.open('rb') as handle:
                    if handle.read(5) == b'%PDF-':
                        return
            except (OSError, subprocess.CalledProcessError):
                pass
            pdf.unlink(missing_ok=True)
    raise RuntimeError('浏览器未能生成 PDF，请检查 Edge 或 Chrome 能否正常启动。')


def print_pdf(chrome, document, pdf):
    if chrome is None:
        return print_windows_pdf(document, pdf)
    # Use Chrome's private DevTools pipe so large PDFs can be read in bounded chunks.
    timeout = 300
    with subprocess.Popen(
        ['/bin/sh', '-c', 'exec 3<&0 4>&1; exec "$@"', 'weread-chrome', str(chrome),
         '--headless', '--disable-background-networking', '--no-first-run',
         f'--user-data-dir={document.with_suffix(".chrome")}', '--remote-debugging-pipe'],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    ) as process:
        deadline = monotonic() + timeout
        pending = bytearray()
        last_id = 0
        session = None
        loaded = set()

        def receive():
            while (separator := pending.find(b'\0')) < 0:
                if not select([process.stdout], [], [], max(0, deadline - monotonic()))[0]:
                    raise subprocess.TimeoutExpired('Chrome PDF', timeout)
                data = os.read(process.stdout.fileno(), 65536)
                if not data:
                    code = process.poll()
                    reason = f'（状态码 {code}）' if code is not None else ''
                    raise RuntimeError(f'Chrome PDF 打印连接提前关闭{reason}。')
                pending.extend(data)
            response = json.loads(pending[:separator])
            del pending[:separator + 1]
            event = response.get('method')
            if event == 'Page.lifecycleEvent':
                params = response['params']
                if params['name'] == 'load':
                    loaded.add(params['loaderId'])
            if event in ('Inspector.targetCrashed', 'Target.targetCrashed'):
                raise RuntimeError('Chrome 在 PDF 打印时崩溃。')
            return response

        def command(method, **params):
            nonlocal last_id
            last_id += 1
            request = {'id': last_id, 'method': method, 'params': params}
            if session:
                request['sessionId'] = session
            try:
                process.stdin.write(json.dumps(request).encode() + b'\0')
                process.stdin.flush()
            except BrokenPipeError as error:
                raise RuntimeError('Chrome 提前关闭了 PDF 打印连接。') from error
            while (response := receive()).get('id') != last_id:
                pass
            if 'error' in response:
                raise RuntimeError(f'Chrome 无法完成 PDF 打印步骤（{method}）。')
            return response['result']

        try:
            target = command('Target.createTarget', url='about:blank')['targetId']
            session = command('Target.attachToTarget', targetId=target, flatten=True)['sessionId']
            command('Page.enable')
            command('Page.setLifecycleEventsEnabled', enabled=True)
            page = command('Page.navigate', url=document.as_uri())
            loader = page.get('loaderId')
            if page.get('errorText') or not loader:
                raise RuntimeError('Chrome 无法打开待打印的书籍。')
            while loader not in loaded:
                receive()
            stream = command('Page.printToPDF', transferMode='ReturnAsStream', preferCSSPageSize=True,
                             displayHeaderFooter=False, generateTaggedPDF=False, printBackground=True)['stream']
            with pdf.open('wb') as output:
                while True:
                    chunk = command('IO.read', handle=stream, size=1024 * 1024)
                    data = chunk['data']
                    output.write(b64decode(data) if chunk.get('base64Encoded') else data.encode())
                    if chunk.get('eof'):
                        break
            command('IO.close', handle=stream)
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()



def merge_pdf_parts(parts, pdf):
    from pypdf import PdfReader, PdfWriter
    from pypdf.errors import PyPdfError

    try:
        writer = PdfWriter()
        for part in parts:
            reader = PdfReader(part, strict=True)
            if not reader.pages:
                raise RuntimeError('浏览器生成了空白的 PDF 分段。')
            writer.append(reader, import_outline=False)
        writer.write(pdf)
    except PyPdfError as error:
        raise RuntimeError('PDF 分段排版已完成，但合并失败。') from error
