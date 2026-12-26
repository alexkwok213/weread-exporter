"""Install, launch and uninstall the package in an isolated test directory."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('installer', type=Path)
    parser.add_argument('--source', type=Path, default=ROOT / 'dist/WeReadWindows')
    args = parser.parse_args()
    build = (ROOT / 'build').resolve()
    build.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='installer-smoke-', dir=build) as temp:
        root = Path(temp).resolve()
        assert root.is_relative_to(build)
        app, prefs, scratch = root / 'installed', root / 'prefs', root / 'tmp'
        scratch.mkdir()
        config = prefs / 'WeReadExporter/desktop_state.json'
        config.parent.mkdir(parents=True)
        config.write_text(json.dumps({'settings': {'auto': False, 'output': str(root / 'exports')},
                                      'preserve_me': 'settings'}), 'utf-8')
        sentinel = root / 'exported-book.epub'
        sentinel.write_bytes(b'existing user export')
        subprocess.run([str(args.installer.resolve()), '/VERYSILENT', '/SUPPRESSMSGBOXES',
                        '/NORESTART', '/SP-', '/NOICONS', '/TASKS=', '/DIR=' + str(app)],
                       check=True, timeout=120)
        for source in args.source.rglob('*'):
            if source.is_file():
                installed = app / source.relative_to(args.source)
                assert installed.is_file(), installed
                assert hashlib.sha256(source.read_bytes()).digest() == hashlib.sha256(installed.read_bytes()).digest(), installed
        environment = dict(os.environ, LOCALAPPDATA=str(prefs), TEMP=str(scratch), TMP=str(scratch))

        def cli(*arguments, binary=app / 'weread-exporter.exe'):
            result = subprocess.run([str(binary), *arguments], env=environment,
                                    capture_output=True, encoding='utf-8', timeout=20,
                                    creationflags=subprocess.CREATE_NO_WINDOW)
            return result.returncode, json.loads(result.stdout)

        code, status = cli('status')
        assert code == 0 and status['ok'] and not status['busy']
        assert cli('status', '--format', 'pdf')[1]['output_format'] == 'pdf'
        code, usage = cli('export')
        assert code == 2 and usage['kind'] == 'usage'
        with ZipFile(args.installer.parent / 'WeReadExporter-Windows-x64-CLI.zip') as archive:
            assert 'WeReadCLI/weread-exporter.exe' in archive.namelist()
            assert 'WeReadCLI/WeReadWindows.exe' not in archive.namelist()
            archive.extractall(root / 'cli-only')
        code, standalone = cli('status', binary=root / 'cli-only/WeReadCLI/weread-exporter.exe')
        assert code == 0 and standalone['ok'], 'CLI-only ZIP must work without the desktop executable'
        assert cli('status', '--format', 'pdf', binary=root / 'cli-only/WeReadCLI/weread-exporter.exe')[1]['ok']
        process = subprocess.Popen([str(app / 'WeReadWindows.exe')], env=environment, cwd=app)
        try:
            time.sleep(4)
            assert process.poll() is None, 'Installed application exited during startup'
            code, busy = cli('export', '--all')
            assert code == 3 and busy['kind'] == 'busy', 'Desktop must exclude concurrent CLI writers'
            assert cli('status')[1]['busy']
        finally:
            if process.poll() is None:
                process.terminate()
            process.wait(timeout=15)
        assert not cli('status')[1]['busy'], 'Writer lock must be released when desktop exits'
        uninstallers = list(app.glob('unins*.exe'))
        assert len(uninstallers) == 1
        assert app.resolve().is_relative_to(root)
        subprocess.run([str(uninstallers[0]), '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART'],
                       check=True, timeout=90)
        for _ in range(50):
            if not (app / 'WeReadWindows.exe').exists():
                break
            time.sleep(0.2)
        assert not (app / 'WeReadWindows.exe').exists()
        assert json.loads(config.read_text('utf-8'))['preserve_me'] == 'settings'
        assert sentinel.read_bytes() == b'existing user export'
    print('Installer passed: files, GUI/CLI startup, JSON exit codes, writer exclusion, uninstall and retained data')


if __name__ == '__main__':
    main()
