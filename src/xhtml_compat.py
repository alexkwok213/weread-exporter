"""XHTML normalization shared by the Mac and Windows exporters."""
from html.parser import HTMLParser
from html.entities import name2codepoint
import re
import xml.etree.ElementTree as ET

EPUB_COVER_STYLE = '''
html, body { height: 100%; margin: 0; padding: 0; }
body * { margin: 0; padding: 0; line-height: 0; }
body img, body svg {
    position: absolute; top: 0; left: 0; width: 100%; height: 100%;
    max-width: 100% !important; max-height: 100% !important; object-fit: contain;
}
'''


def parse_xhtml(blob):
    """Normalize named entities, repeated data attributes and orphan end tags."""
    text = blob.decode('utf-8')
    # XHTML named entities need numeric equivalents in a standalone XML parser.
    text = re.sub(r'<!--[\s\S]*?-->|<!\[CDATA\[[\s\S]*?\]\]>|&([A-Za-z][A-Za-z0-9]*);|&(?!#\d+;|#x[0-9a-fA-F]+;|[A-Za-z][A-Za-z0-9]*;)',
                  lambda match: '&#' + str(name2codepoint[match[1]]) + ';'
                  if match[1] in name2codepoint else '&amp;' if match[0] == '&' else match[0], text)
    try:
        return ET.fromstring(text), 0
    except ET.ParseError as original_error:
        line_offsets = [0]
        for line in text.splitlines(keepends=True):
            line_offsets.append(line_offsets[-1] + len(line))
        removals = []
        closing_removals = []

        class DuplicateScanner(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=False)
                self.stack = []
                self.misnested = False

            def handle_starttag(self, tag, attrs):
                self.stack.append(tag)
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
                self.stack.pop()

            def handle_endtag(self, tag):
                if self.stack and self.stack[-1] == tag:
                    self.stack.pop()
                elif tag in self.stack:
                    self.misnested = True
                else:
                    line, column = self.getpos()
                    offset = line_offsets[line - 1] + column
                    match = re.match(r'</' + re.escape(tag) + r'\s*>', text[offset:], re.IGNORECASE)
                    if match:
                        closing_removals.append((offset, offset + match.end()))

        scanner = DuplicateScanner()
        scanner.feed(text)
        scanner.close()
        if scanner.misnested or not (removals or closing_removals):
            raise original_error
        for start, end in sorted(removals + closing_removals, reverse=True):
            text = text[:start] + text[end:]
        return ET.fromstring(text), len(removals)
