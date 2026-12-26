"""Write Markdown bundles and plain text from prepared book chapters."""
from base64 import b64decode
from binascii import Error
from contextlib import nullcontext
from itertools import count
from mimetypes import guess_extension
from pathlib import Path
import posixpath
import re
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote, unquote_to_bytes, urlsplit


FORMATS = ('epub', 'markdown', 'txt', 'pdf')


def existing_export(record):
    name = record.get('export_path') or record.get('epub')
    if not name:
        return ''
    path = Path(name)
    if path.is_file() and (path.suffix != '.md' or (path.parent / 'images').is_dir()):
        return str(path)
    return ''


def tag(node):
    return node.tag.rsplit('}', 1)[-1] if isinstance(node.tag, str) else ''


def write_text_book(output, title, author, chapters, images, output_format, publication=None):
    """Write ordered (path, chapter title, XML document) tuples and their local images."""
    if output_format not in ('markdown', 'txt'):
        raise ValueError('不支持的导出格式')
    markdown = output_format == 'markdown'
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', title)
    stem = stem.encode('utf-8')[:160].decode('utf-8', errors='ignore').strip(' .') or '微信读书'
    if re.match(r'(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\.|$)', stem, re.I):
        stem = '_' + stem
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    chapters = [(path, name, next((node for node in doc.iter() if tag(node) == 'body'), doc))
                for path, name, doc in chapters]
    if not chapters:
        raise ValueError('没有可导出的章节')
    anchors = {}
    if markdown:
        for index, (path, _, body) in enumerate(chapters, 1):
            anchors[path, ''] = f'chapter-{index}'
            for number, node in enumerate(body.iter(), 1):
                name = node.get('id') or (node.get('name') if tag(node) == 'a' else None)
                if name:
                    anchors.setdefault((path, name), f'chapter-{index}-{number}')

    def escape(value):
        return re.sub(r'([\\\x60*_\[\]<>#|~])', r'\\\1', value) if markdown else value

    def text(value):
        return escape(re.sub(r'\s+', ' ', value or ''))

    def reference(path, url):
        if not url.path:
            return path
        return posixpath.normpath(posixpath.join(posixpath.dirname(path), unquote(url.path)))

    with TemporaryDirectory(prefix='.weread-', dir=output) as temporary:
        folder = Path(temporary) / 'book'
        folder.mkdir()
        image_folder = folder / 'images'
        if markdown:
            image_folder.mkdir()
        copied = {}

        def picture(node, path):
            alt = text(node.get('alt') or node.get('aria-label') or node.get('title') or '')
            if not markdown:
                return alt
            src = node.get('src') or node.get('href') or node.get('{http://www.w3.org/1999/xlink}href') or ''
            url = urlsplit(src)
            key = src if url.scheme or url.netloc else reference(path, url)
            if key not in copied:
                asset = images.get(key)
                if asset is None and src.startswith('data:image/'):
                    header, comma, data = src.partition(',')
                    if comma:
                        mime = header[5:].split(';', 1)[0]
                        try:
                            blob = unquote_to_bytes(data)
                            if header.endswith(';base64'):
                                blob = b64decode(blob, validate=True)
                            asset = (blob, mime) if blob else None
                        except Error:
                            pass
                if asset is None:
                    if url.path and not (url.scheme or url.netloc):
                        raise FileNotFoundError('缺少配图 ' + unquote(url.path))
                    return alt
                blob, mime = asset
                suffix = '.jpg' if mime == 'image/jpeg' else guess_extension(mime) or '.img'
                filename = f'{len(copied)+1:04d}{suffix}'
                (image_folder / filename).write_bytes(blob)
                copied[key] = 'images/' + filename
            return f'![{alt}]({copied[key]})'

        def children(node, path):
            return text(node.text) + ''.join(render(child, path) + text(child.tail) for child in node)

        def table(node, path):
            cells = [[cell for cell in row if tag(cell) in ('th', 'td')] for row in node.iter() if tag(row) == 'tr']
            rows = [[re.sub(r'\s+', ' ', children(cell, path)).strip() for cell in row] for row in cells if row]
            caption = next((children(child, path).strip() for child in node if tag(child) == 'caption'), '')
            if not rows:
                return caption
            if markdown:
                width = max(map(len, rows))
                if not any(tag(cell) == 'th' for cell in next(row for row in cells if row)):
                    rows.insert(0, [''] * width)
                rows.insert(1, ['---'] * width)
                lines = ['| ' + ' | '.join(row + [''] * (width - len(row))) + ' |' for row in rows]
            else:
                lines = ['\t'.join(row) for row in rows]
            return '\n\n' + '\n\n'.join(part for part in (caption, '\n'.join(lines)) if part) + '\n\n'

        def render(node, path):
            kind = tag(node)
            if kind in ('', 'script', 'style', 'head', 'template'):
                return ''
            name = node.get('id') or (node.get('name') if kind == 'a' else None)
            anchor = anchors.get((path, name))
            marker = f'<a id="{anchor}"></a>' if anchor else ''
            if kind in ('img', 'image'):
                return marker + picture(node, path)
            if kind == 'br':
                return '  \n' if markdown else '\n'
            if kind == 'table':
                return marker + table(node, path)
            if kind == 'pre':
                raw = ''.join(node.itertext()).strip('\r\n')
                if markdown and 'white-space: pre-wrap' not in node.get('style', ''):
                    fence = '~' * max(3, 1 + max(map(len, re.findall(r'~+', raw)), default=0))
                    return marker + f'\n\n{fence}\n{raw}\n{fence}\n\n'
                return marker + '\n\n' + escape(raw) + '\n\n'
            if kind in ('ul', 'ol'):
                lines = []
                for index, item in enumerate((child for child in node if tag(child) == 'li'), 1):
                    prefix = f'{index}. ' if kind == 'ol' else '- '
                    body = render(item, path).strip()
                    lines.append(prefix + body.replace('\n', '\n' + ' ' * len(prefix)))
                return marker + '\n\n' + '\n'.join(lines) + '\n\n'
            body = children(node, path)
            if markdown and kind == 'a' and body.strip():
                url = urlsplit(node.get('href') or '')
                if url.scheme in ('https', 'http', 'mailto'):
                    href = quote(url.geturl(), safe=':/?&=#%+@,;-_')
                    body = f'[{body.strip()}](<{href}>)'
                elif not (url.scheme or url.netloc) and (url.path or url.fragment):
                    target = anchors.get((reference(path, url), unquote(url.fragment)))
                    if target:
                        body = f'[{body.strip()}](#{target})'
            if markdown and kind in ('b', 'strong', 'em', 'i') and body.strip():
                mark = '**' if kind in ('b', 'strong') else '*'
                body = mark + body.strip() + mark
            if re.fullmatch(r'h[1-6]', kind):
                prefix = '#' * min(6, int(kind[1]) + 1) + ' ' if markdown else ''
                return '\n\n' + (marker + '\n\n' if marker else '') + prefix + body.strip() + '\n\n'
            if kind in ('body', 'p', 'div', 'section', 'article', 'figure', 'figcaption', 'blockquote', 'aside', 'hr'):
                return '\n\n' + marker + body.strip() + '\n\n'
            return marker + body

        parts = [('# ' if markdown else '') + text(title or stem)]
        if author:
            parts.append('作者 ' + text(author))
        for path, name, body in chapters:
            if markdown:
                parts.append(f'<a id="{anchors[path, ""]}"></a>')
            heading = next((node for node in body.iter() if re.fullmatch(r'h[1-6]', tag(node))), None)
            if name and (heading is None or ''.join(heading.itertext()).strip() != name.strip()):
                parts.append(('## ' if markdown else '') + text(name))
            parts.append(render(body, path).strip())
        document = folder / (stem + ('.md' if markdown else '.txt'))
        document.write_text('\n\n'.join(part for part in parts if part) + '\n', encoding='utf-8', newline='\n')
        with (publication if publication is not None else nullcontext()):
            for index in count(1):
                name = stem if index == 1 else f'{stem}（{index}）'
                target = output / (name if markdown else name + '.txt')
                if target.exists() or target.is_symlink():
                    continue
                try:
                    (folder if markdown else document).rename(target)
                except OSError:
                    if target.exists() or target.is_symlink():
                        continue
                    raise
                return target / document.name if markdown else target
