"""XHTML normalization shared by the Mac and Windows exporters."""
from html.parser import HTMLParser
from html.entities import name2codepoint
import re
import xml.etree.ElementTree as ET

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
