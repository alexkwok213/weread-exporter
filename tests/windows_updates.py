import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import win_updates


def release(tag, windows=True, **metadata):
    assets = [{'name': 'WeReadExporter-Windows-x64-Setup.exe'}] if windows else []
    return dict(tag_name=tag, assets=assets, **metadata)


class WindowsUpdateTest(unittest.TestCase):
    def test_chooses_latest_stable_windows_version_numerically(self):
        releases = [
            release('v3.0.0', windows=False),
            release('v2.12.0', prerelease=True),
            release('v2.11.0', draft=True),
            release('v2.9.0'),
            release('v2.10.0'),
        ]
        with patch.object(win_updates, '_read', return_value=json.dumps(releases).encode()):
            self.assertEqual(win_updates.latest_windows_release(), 'v2.10.0')

    def test_rate_limit_falls_back_to_public_release_assets(self):
        base = win_updates.RELEASES_URL
        feed = f"""<feed xmlns="http://www.w3.org/2005/Atom">
          <entry><link href="{base}/tag/v3.0.0"/></entry>
          <entry><link href="{base}/tag/v2.10.0"/></entry>
        </feed>""".encode()
        installer = b'<a href="/alexkwok213/weread-exporter/releases/download/v2.10.0/WeReadExporter-Windows-x64-Setup.exe">Windows</a>'
        limited = HTTPError(win_updates._API_URL, 403, 'Rate limit', None, None)
        with patch.object(win_updates, '_read', side_effect=(limited, feed, b'Mac only', installer)):
            self.assertEqual(win_updates.latest_windows_release(), 'v2.10.0')

    def test_missing_windows_release_does_not_report_up_to_date(self):
        with patch.object(win_updates, '_read', return_value=b'[]'):
            with self.assertRaises(ValueError):
                win_updates.latest_windows_release()
