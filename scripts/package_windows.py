"""Package the built Windows app as a per-user installer and a portable ZIP."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import subprocess
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True)
    parser.add_argument('--app-dir', type=Path, default=ROOT / 'dist/WeReadWindows')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist/windows-release')
    parser.add_argument('--iscc', type=Path, default=Path(os.environ.get(
        'ISCC_EXE', 'C:/Program Files (x86)/Inno Setup 6/ISCC.exe')))
    args = parser.parse_args()
    if not re.fullmatch(r'\d+\.\d+\.\d+', args.version):
        parser.error('--version must be a numeric version such as 2.6.0')
    app, output = args.app_dir.resolve(), args.output.resolve()
    if not all((app / name).is_file() for name in ('WeReadWindows.exe', 'weread-exporter.exe')) or not args.iscc.is_file():
        parser.error('Build installer/windows.spec first and provide an Inno Setup compiler with --iscc')
    files = sorted(p for p in app.rglob('*') if p.is_file())
    for path in files:
        if path.suffix.lower() in ('.epub', '.res', '.db', '.sqlite') or path.name == 'desktop_state.json':
            parser.error('User data must not be included in a release: ' + str(path))
    output.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(args.iscc.resolve()), '/Qp', '/DAppVersion=' + args.version,
                    '/DAppSource=' + str(app), '/DPackageOutput=' + str(output),
                    str(ROOT / 'installer/windows.iss')], check=True)
    portable = output / 'WeReadExporter-Windows-x64-Portable.zip'
    with ZipFile(portable, 'w', ZIP_DEFLATED) as archive:
        for path in files:
            archive.write(path, 'WeReadWindows/' + path.relative_to(app).as_posix())
        archive.write(ROOT / 'LICENSE', 'WeReadWindows/LICENSE.txt')
    cli = output / 'WeReadExporter-Windows-x64-CLI.zip'
    with ZipFile(cli, 'w', ZIP_DEFLATED) as archive:
        for path in files:
            relative = path.relative_to(app)
            if relative.name != 'WeReadWindows.exe' and not {'win_web', 'webview2-sdk'}.intersection(relative.parts):
                archive.write(path, 'WeReadCLI/' + relative.as_posix())
        archive.write(ROOT / 'LICENSE', 'WeReadCLI/LICENSE.txt')
    installer = output / 'WeReadExporter-Windows-x64-Setup.exe'
    checksums = []
    for path in (installer, portable, cli):
        with path.open('rb') as stream:
            digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        checksums.append(digest + '  ' + path.name)
        print(path.name, path.stat().st_size, 'bytes')
    (output / 'SHA256SUMS.txt').write_text('\n'.join(checksums) + '\n', 'ascii')


if __name__ == '__main__':
    main()
