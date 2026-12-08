"""Test the macOS packaging protocol without using a real signing identity."""
import hashlib
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import package_macos as release


class MacReleaseTest(unittest.TestCase):
    @patch.object(release.subprocess, 'check_output')
    def test_selects_only_installed_developer_id_application_identity(self, command):
        developer_id = 'Developer ID Application: Example (TEAM123456)'
        fingerprint = 'A' * 40
        command.return_value = (
            f'  1) {fingerprint} "{developer_id}"\n'
            f'  2) {"B" * 40} "Apple Development: Example (TEAM123456)"\n'
            '     2 valid identities found\n'
        )
        self.assertEqual(release.signing_identity(developer_id), fingerprint)
        self.assertEqual(release.signing_identity(fingerprint.lower()), fingerprint)
        with self.assertRaisesRegex(ValueError, 'Developer ID Application'):
            release.signing_identity('B' * 40)

    @patch.object(release.subprocess, 'run')
    def test_signs_bundled_native_runtime_before_the_app(self, command):
        with tempfile.TemporaryDirectory() as folder:
            app = Path(folder) / 'Example.app'
            runtime = app / 'Contents/Resources/Python'
            executable = runtime / 'bin/python3'
            extension = runtime / 'lib/dyn/_sqlite3.so'
            for item in (executable, extension):
                item.parent.mkdir(parents=True, exist_ok=True)
                item.write_bytes(bytes.fromhex('cffaedfe'))
            (runtime / 'bin/python3.12').symlink_to('python3')
            (runtime / 'lib/python.py').write_text('print("example")')

            release.sign_application(app, 'A' * 40)

            commands = [call.args[0] for call in command.call_args_list]
            targets = [Path(cmd[-1]) for cmd in commands if '--sign' in cmd]
            self.assertEqual(targets, [extension, executable, app])
            self.assertTrue(all('--timestamp' in cmd and '--options' in cmd for cmd in commands if '--sign' in cmd))
            self.assertIn('--verify', commands[-1])

    @patch.object(release.subprocess, 'run')
    def test_accepted_notarization_staples_and_verifies_the_ticket(self, command):
        command.return_value = subprocess.CompletedProcess([], 0, stdout='{"status":"Accepted","id":"record-1"}')
        image = Path('/tmp/Application.dmg')
        release.notarize(image, 'example-profile')
        commands = [call.args[0] for call in command.call_args_list]
        self.assertEqual(commands[0], ['xcrun', 'notarytool', 'submit', str(image),
                                      '--keychain-profile', 'example-profile', '--wait', '--output-format', 'json'])
        self.assertEqual(commands[1:], [
            ['xcrun', 'stapler', 'staple', str(image)],
            ['xcrun', 'stapler', 'validate', str(image)],
        ])

    @patch.object(release.subprocess, 'run')
    def test_rejected_notarization_never_staples(self, command):
        command.return_value = subprocess.CompletedProcess([], 0, stdout='{"status":"Invalid","id":"record-2"}')
        with self.assertRaisesRegex(ValueError, 'Invalid.*record-2'):
            release.notarize(Path('/tmp/Application.dmg'), 'example-profile')
        command.assert_called_once()

    def test_only_verified_disk_image_and_post_staple_checksum_are_published(self):
        for status in ('Accepted', 'Invalid'):
            with self.subTest(status=status), tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                destination = root / 'output'

                def tool(args, **kwargs):
                    if args[0] == sys.executable:
                        output = Path(args[-1]) / 'macos-build.noindex'
                        info = output / (release.APP_NAME + '.app') / 'Contents/Info.plist'
                        info.parent.mkdir(parents=True)
                        info.write_bytes(plistlib.dumps({'CFBundleShortVersionString': '2.10.2'}))
                    elif args[:2] == ['/usr/bin/hdiutil', 'create']:
                        stage = Path(args[args.index('-srcfolder') + 1])
                        self.assertEqual(stage.name, 'macos-build.noindex')
                        self.assertEqual(sorted(entry.name for entry in stage.iterdir()),
                                         ['Applications', release.APP_NAME + '.app'])
                        Path(args[-1]).write_bytes(b'disk-image')
                    elif args[:3] == ['xcrun', 'notarytool', 'submit']:
                        return subprocess.CompletedProcess(args, 0, stdout=f'{{"status":"{status}","id":"test"}}')
                    elif args[:3] == ['xcrun', 'stapler', 'staple']:
                        with Path(args[-1]).open('ab') as image:
                            image.write(b'-ticket')
                    return subprocess.CompletedProcess(args, 0)

                with patch.object(release.subprocess, 'run', side_effect=tool):
                    if status == 'Invalid':
                        with self.assertRaisesRegex(ValueError, 'notarization Invalid'):
                            release.package(root / 'python', 'A' * 40, 'test-profile', destination)
                        self.assertFalse(destination.exists())
                        continue
                    release.package(root / 'python', 'A' * 40, 'test-profile', destination)

                image = next(destination.glob('*.dmg'))
                self.assertEqual(image.read_bytes(), b'disk-image-ticket')
                digest = hashlib.sha256(image.read_bytes()).hexdigest()
                self.assertEqual((destination / 'SHA256SUMS.txt').read_text(), f'{digest}  {image.name}\n')


if __name__ == '__main__':
    unittest.main()
