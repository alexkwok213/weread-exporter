#!/usr/bin/env python3
"""Build, Developer ID sign, and notarize a macOS release disk image."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import plistlib
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = '微信读书导出助手'
MACHO_HEADERS = {
    bytes.fromhex(header) for header in (
        'feedface', 'feedfacf', 'cefaedfe', 'cffaedfe',
        'cafebabe', 'bebafeca', 'cafebabf', 'bfbafeca',
    )
}


def signing_identity(selection):
    output = subprocess.check_output(
        ['/usr/bin/security', 'find-identity', '-v', '-p', 'codesigning'], text=True)
    identities = re.findall(r'^\s*\d+\) ([0-9A-Fa-f]{40}) "(Developer ID Application: [^"]+)"', output, re.M)
    matches = {digest for digest, name in identities if selection == name or selection.upper() == digest.upper()}
    if len(matches) != 1:
        raise ValueError('Select one valid Developer ID Application certificate with its private key in the keychain.')
    return matches.pop()


def sign_application(app, identity):
    runtime = app / 'Contents/Resources/Python'
    code = []
    for path in runtime.rglob('*'):
        if not path.is_symlink() and path.is_file():
            with path.open('rb') as handle:
                if handle.read(4) in MACHO_HEADERS:
                    code.append(path)
    signing = ['/usr/bin/codesign', '--force', '--sign', identity, '--timestamp', '--options', 'runtime']
    for path in [*sorted(code, key=lambda p: (-len(p.parts), p)), app]:
        subprocess.run([*signing, str(path)], check=True)
    subprocess.run(['/usr/bin/codesign', '--verify', '--deep', '--strict', str(app)], check=True)


def notarize(image, profile):
    result = subprocess.run(
        ['xcrun', 'notarytool', 'submit', str(image), '--keychain-profile', profile,
         '--wait', '--output-format', 'json'], stdout=subprocess.PIPE, text=True)
    try:
        submission = json.loads(result.stdout)
    except json.JSONDecodeError:
        result.check_returncode()
        raise ValueError('Apple did not return a notarization result.') from None
    if submission.get('status') != 'Accepted':
        status = submission.get('status', 'unknown')
        identifier = submission.get('id', 'unavailable')
        raise ValueError(f'Apple notarization {status} (submission {identifier}). '
                         'Use notarytool log with the submission ID and the same keychain profile.')
    result.check_returncode()
    subprocess.run(['xcrun', 'stapler', 'staple', str(image)], check=True)
    subprocess.run(['xcrun', 'stapler', 'validate', str(image)], check=True)


def package(runtime, identity, profile, output):
    if output.exists():
        raise ValueError(f'Output directory already exists: {output}')
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix='.weread-macos-', dir=output.parent) as temporary:
        work = Path(temporary)
        stage = work / 'macos-build.noindex'
        subprocess.run([sys.executable, str(ROOT / 'scripts/build.py'),
                        '--python-runtime', str(runtime), '--output', str(work)], check=True)
        app = stage / (APP_NAME + '.app')
        sign_application(app, identity)
        subprocess.run([str(app / 'Contents/Resources/weread-exporter'), '--version'], check=True)
        info = plistlib.loads((app / 'Contents/Info.plist').read_bytes())
        version = info['CFBundleShortVersionString']
        (stage / 'Applications').symlink_to('/Applications', target_is_directory=True)
        artifacts = work / 'artifacts'
        artifacts.mkdir()
        image = artifacts / f'WeReadExporter-{version}-macOS-{platform.machine()}.dmg'
        subprocess.run(['/usr/bin/hdiutil', 'create', '-quiet', '-fs', 'HFS+', '-format', 'UDZO',
                        '-volname', APP_NAME, '-srcfolder', str(stage), str(image)], check=True)
        subprocess.run(['/usr/bin/codesign', '--sign', identity, '--timestamp', str(image)], check=True)
        notarize(image, profile)
        subprocess.run(['/usr/bin/codesign', '--verify', '--strict', str(image)], check=True)
        subprocess.run(['/usr/bin/hdiutil', 'verify', '-quiet', str(image)], check=True)
        digest = hashlib.sha256()
        with image.open('rb') as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b''):
                digest.update(chunk)
        (artifacts / 'SHA256SUMS.txt').write_text(f'{digest.hexdigest()}  {image.name}\n', encoding='utf-8')
        artifacts.rename(output)
    print(output / image.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--python-runtime', required=True, type=Path)
    parser.add_argument('--developer-id', required=True, help='Exact Developer ID Application name or certificate SHA-1')
    parser.add_argument('--notary-profile', required=True, help='Local notarytool keychain profile name')
    parser.add_argument('--output', type=Path, default=ROOT / 'dist' / 'macos-release',
                        help='New directory for the notarized DMG and SHA256SUMS.txt')
    args = parser.parse_args()
    try:
        identity = signing_identity(args.developer_id)
        package(args.python_runtime.resolve(), identity, args.notary_profile, args.output.resolve())
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Mac release build failed: {error}\n')


if __name__ == '__main__':
    main()
