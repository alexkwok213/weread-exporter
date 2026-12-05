"""Render the Windows release body from the version entry and shared download links."""
import argparse
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]


def render(tag):
    version = tag.removeprefix('v')
    changelog = (ROOT / 'CHANGELOG.md').read_text(encoding='utf-8')
    heading = re.escape(f'## [{version}]')
    entry = re.search(rf'^{heading}[^\n]*\n(.*?)(?=^## |^\[[^\]]+\]:|\Z)',
                      changelog, re.MULTILINE | re.DOTALL)
    changes = entry.group(1).strip() if entry else ''
    downloads = (ROOT / 'docs/windows-release-notes.md').read_text(encoding='utf-8')
    downloads = downloads.replace('{{tag}}', tag).strip()
    if changes:
        return f'## 本版变更\n\n{changes}\n\n{downloads}\n', 'authored'
    return downloads + '\n', 'generated'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tag', help='Windows release tag, such as v2.7.0')
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', args.tag):
        parser.error('tag must use the form vX.Y.Z')
    body, state = render(args.tag)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(body, encoding='utf-8')
    print(state)


if __name__ == '__main__':
    main()
