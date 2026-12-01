"""Local UI helpers: WeRead search, launcher discovery, extraction progress."""
from pathlib import Path
import json
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import windows_app


class SearchTest(unittest.TestCase):
    def test_blank_query_short_circuits(self):
        self.assertEqual(windows_app.search_books(''), [])
        self.assertEqual(windows_app.search_books('   '), [])

    def test_results_are_normalised(self):
        payload = {'books': [
            {'bookInfo': {'bookId': 915288, 'title': '亲密关系', 'author': '作者',
                          'newRating': 766, 'price': 29.9, 'cover': 'https://c/1.jpg',
                          'intro': '第一行\n第二行'}},
            {'bookInfo': {'bookId': 0, 'title': '', 'author': ''}},
        ]}
        response = mock.MagicMock()
        response.read.return_value = json.dumps(payload).encode()
        response.__enter__ = lambda self: self
        response.__exit__ = lambda *args: False
        with mock.patch.object(windows_app.urllib.request, 'urlopen',
                               return_value=response):
            items = windows_app.search_books('亲密关系')
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]['book_id'], '915288')
        self.assertEqual(items[0]['rating'], 76.6)
        self.assertEqual(items[0]['intro'], '第一行 第二行')


class LauncherTest(unittest.TestCase):
    def test_missing_launcher_reports_clearly(self):
        with mock.patch.object(windows_app, 'find_androws_launcher', return_value=None):
            with self.assertRaises(ValueError):
                windows_app.launch_weread()

    def test_launcher_is_invoked_with_package_flags(self):
        with mock.patch.object(windows_app, 'find_androws_launcher',
                               return_value=Path('C:/fake/AndrowsLauncher.exe')):
            with mock.patch.object(windows_app.subprocess, 'Popen') as popen:
                windows_app.launch_weread()
        command = popen.call_args[0][0]
        self.assertIn('--launch-pkg-name', command)
        self.assertIn('com.tencent.weread', command)


class ExtractProgressTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'state.json'
        patcher = mock.patch.object(windows_app, 'EXTRACT_STATUS', self.path)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_idle_without_status_file(self):
        self.assertEqual(windows_app.extract_progress()['state'], 'idle')

    def test_reads_done_state(self):
        self.path.write_text(json.dumps({'state': 'done', 'updated': 0}), 'utf-8')
        status = windows_app.extract_progress()
        self.assertEqual(status['state'], 'done')
        self.assertIn('age', status)

    def test_stale_running_is_flagged(self):
        self.path.write_text(json.dumps({'state': 'running', 'updated': 0}), 'utf-8')
        self.assertEqual(windows_app.extract_progress()['state'], 'stale')

    def test_corrupt_status_is_idle(self):
        self.path.write_text('not json', 'utf-8')
        self.assertEqual(windows_app.extract_progress()['state'], 'idle')


if __name__ == '__main__':
    unittest.main()


class EpubAppTest(unittest.TestCase):
    def test_prog_id_is_mapped_to_friendly_name(self):
        self.assertEqual(windows_app.epub_app_name('KWPS.EPUB.9'), 'WPS Office')
        self.assertEqual(windows_app.epub_app_name('Thorium.EPUB'), 'Thorium Reader')
        self.assertEqual(windows_app.epub_app_name('SumatraPDF.epub'), 'SumatraPDF')

    def test_unknown_or_empty_prog_id_is_passed_through(self):
        self.assertEqual(windows_app.epub_app_name(''), '')
        self.assertEqual(windows_app.epub_app_name('Some.Custom.1'), 'Some.Custom.1')

    def test_system_lookup_never_raises(self):
        # Registry probing is best effort: an empty string is a valid answer.
        self.assertIsInstance(windows_app.system_epub_app(), str)


NODE = shutil.which('node')
HARNESS = Path(__file__).with_name('ui_refresh_harness.js')


@unittest.skipUnless(NODE and HARNESS.is_file(), 'node not available')
class FrontendRefreshTest(unittest.TestCase):
    """The refresh button used to fail silently when the local service died.

    The page script is executed in Node against a DOM stub so both the happy
    path and a dead service are checked without a browser.
    """

    def _run(self, mode):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / 'page.html'
            page.write_text(windows_app.PAGE, 'utf-8')
            done = subprocess.run([NODE, str(HARNESS), str(page), mode],
                                  capture_output=True, text=True, timeout=180)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('OK', done.stdout)

    def test_refresh_stays_usable_when_service_answers(self):
        self._run('online')

    def test_refresh_reports_a_dead_service(self):
        self._run('offline')
