"""CLI contract, history isolation, idempotence and cross-process writer safety."""
from contextlib import redirect_stdout, redirect_stderr, nullcontext
from dataclasses import asdict
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import win_cli as cli
import win_library as library
from win_state import writer_session


class CLITest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.output = self.root / 'exports'
        self.state_path = self.root / 'desktop_state.json'
        self.state = {'settings': {'auto': True, 'limit': 5, 'output': str(self.output)},
                      'destinations': {}, 'preserve_me': 'unchanged'}
        self.state_path.write_text(json.dumps(self.state), 'utf-8')
        self.book = library.Book('/data/12345678/books/1/0/', '测试书籍', '作者',
                                 [('正文', ['Text/1.xhtml'])], '', 'v1', 1, 1)

    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = cli.main([*args, '--state', str(self.state_path)])
        return code, json.loads(out.getvalue()), err.getvalue()

    def save_export(self):
        self.output.mkdir()
        self.book.epub = str(self.output / 'existing.epub')
        Path(self.book.epub).write_bytes(b'existing export')
        self.state['destinations'][str(self.output)] = {'exports': {self.book.id: asdict(self.book)}, 'failures': {}}
        self.state_path.write_text(json.dumps(self.state), 'utf-8')

    def fake_export(self, book, output):
        output.mkdir(parents=True, exist_ok=True)
        path = output / (book.id.replace(':', '-') + '.epub')
        path.write_bytes(b'complete synthetic export')
        return path

    def test_status_is_fast_read_only_and_does_not_claim_fresh_cache_data(self):
        self.save_export()
        original = self.state_path.read_bytes()
        with patch.object(cli, 'scan', side_effect=AssertionError('status must not scan')):
            code, data, logs = self.call('status', '--query', '测试 作者')
        self.assertEqual(code, 0)
        self.assertEqual(data['scope'], 'history')
        self.assertEqual(data['count'], 1)
        self.assertTrue(data['books'][0]['exported'])
        self.assertIsNone(data['books'][0]['source_cached'])
        self.assertIsNone(data['books'][0]['ready'])
        self.assertEqual(self.state_path.read_bytes(), original)
        self.assertEqual(logs, '')

    def test_scan_filter_uses_account_scoped_ids_and_keeps_stdout_json(self):
        other = library.Book('/data/12345678/books/2/0/', '其他', '', [], '未下载')
        with patch.object(cli, 'scan', return_value=[self.book, other]) as scan:
            code, data, logs = self.call('scan', '--id', self.book.id)
        scan.assert_called_once_with({self.book.id})
        self.assertEqual(code, 0)
        self.assertEqual([b['id'] for b in data['books']], [self.book.id])
        self.assertIn('Scanning', logs)

    def test_export_records_history_and_repeated_call_skips_existing_file(self):
        with patch.object(cli, 'scan', return_value=[self.book]), \
                patch.object(cli, 'export', side_effect=self.fake_export) as export:
            code, data, _ = self.call('export', '--id', self.book.id, '--id', self.book.id)
            again, repeated, _ = self.call('export', '--id', self.book.id)
        self.assertEqual((code, again), (0, 0))
        self.assertEqual(export.call_count, 1)
        self.assertEqual(data['counts']['exported'], 1)
        self.assertEqual(repeated['counts']['skipped'], 1)
        saved = json.loads(self.state_path.read_text('utf-8'))
        self.assertEqual(saved['settings'], self.state['settings'])
        self.assertEqual(saved['preserve_me'], 'unchanged')
        self.assertGreater(saved['destinations'][str(self.output)]['exports'][self.book.id]['exported_at'], 0)
        self.assertEqual(len(list(self.output.glob('*.epub'))), 1)

    def test_pdf_export_and_history_use_the_selected_format(self):
        self.save_export()
        self.book.fingerprint = ''
        with (patch.object(cli, 'scan', return_value=[self.book]),
              patch.object(library, 'find_disk', return_value=self.root / 'fixture.vhd'),
              patch.object(library, 'library', return_value=nullcontext(None)),
              patch.object(library, 'archives', return_value=[]),
              patch.object(library, 'read', return_value=b'<html><body><p>Chapter text</p></body></html>')):
            code, data, _ = self.call('export', '--all', '--format', 'pdf')
            self.assertEqual(code, 0, data)
            self.assertEqual(data['counts']['exported'], 1)
            _, again, _ = self.call('export', '--id', self.book.id, '--format', 'pdf')
            self.assertEqual(again['counts']['skipped'], 1)
        _, history, _ = self.call('status', '--format', 'pdf')
        path = Path(history['books'][0]['path'])
        self.assertEqual(path.suffix, '.pdf')
        self.assertTrue(path.read_bytes().startswith(b'%PDF-'))
        self.assertEqual(self.call('status')[1]['books'][0]['epub'], str(self.output / 'existing.epub'))

    def test_selected_format_does_not_reuse_or_replace_existing_epub_history(self):
        self.save_export()
        original = self.state_path.read_bytes()
        path = self.output / '测试书籍' / '测试书籍.md'

        def export(book, output, output_format):
            self.assertEqual((book.id, output, output_format), (self.book.id, self.output, 'markdown'))
            (path.parent / 'images').mkdir(parents=True)
            path.write_text('# 测试书籍', 'utf-8')
            return path

        with patch.object(cli, 'scan', return_value=[self.book]), patch.object(cli, 'export', side_effect=export) as create:
            code, first, _ = self.call('export', '--id', self.book.id, '--format', 'markdown')
            again, repeated, _ = self.call('export', '--id', self.book.id, '--format', 'markdown')
        self.assertEqual((code, again, create.call_count), (0, 0, 1))
        self.assertEqual(first['output_format'], 'markdown')
        self.assertEqual(first['results'][0]['path'], str(path))
        self.assertEqual(first['results'][0]['epub'], '')
        self.assertEqual(repeated['counts']['skipped'], 1)
        _, markdown, _ = self.call('status', '--format', 'markdown')
        _, epub, _ = self.call('status')
        _, txt, _ = self.call('status', '--format', 'txt')
        self.assertEqual(markdown['books'][0]['path'], str(path))
        self.assertEqual(epub['books'][0]['epub'], str(self.output / 'existing.epub'))
        self.assertEqual(txt['count'], 0)
        saved = json.loads(self.state_path.read_bytes())
        initial = json.loads(original)
        self.assertEqual(saved['settings'], initial['settings'])
        self.assertEqual(saved['destinations'][str(self.output)]['exports'],
                         initial['destinations'][str(self.output)]['exports'])

    def test_updated_fingerprint_is_exported_instead_of_reusing_stale_history(self):
        self.save_export()
        self.book.fingerprint = 'v2'
        with patch.object(cli, 'scan', return_value=[self.book]), \
                patch.object(cli, 'export', side_effect=self.fake_export) as export:
            code, data, _ = self.call('export', '--id', self.book.id)
        self.assertEqual(code, 0)
        self.assertEqual(data['counts']['exported'], 1)
        export.assert_called_once()

    def test_partial_batch_reports_unready_and_failed_books_but_finishes_others(self):
        unready = library.Book('/data/12345678/books/2/0/', '未完成', '', [], '正文缺失')
        failed = library.Book('/data/12345678/books/3/0/', '失败书籍', '', self.book.chapters, '', 'v1')
        def export(book, output):
            if book.id == failed.id:
                raise ValueError('测试图片缺失')
            book.warnings = ['测试排版提示']
            return self.fake_export(book, output)
        with patch.object(cli, 'scan', return_value=[self.book, unready, failed]), patch.object(cli, 'export', export):
            code, data, _ = self.call('export', '--all', '--jobs', '2')
        self.assertEqual(code, 1)
        self.assertFalse(data['ok'])
        self.assertEqual(data['counts']['exported'], 1)
        self.assertEqual(data['counts']['not_ready'], 1)
        self.assertEqual(data['counts']['failed'], 1)
        self.assertIn(['测试排版提示'], [r.get('warnings') for r in data['results']])
        saved = json.loads(self.state_path.read_text('utf-8'))['destinations'][str(self.output)]
        self.assertIn(failed.id, saved['failures'])
        self.assertIn(self.book.id, saved['exports'])

    def test_explicit_output_keeps_desktop_settings_and_other_destinations(self):
        self.save_export()
        elsewhere = self.root / 'elsewhere'
        with patch.object(cli, 'scan', return_value=[self.book]), patch.object(cli, 'export', side_effect=self.fake_export):
            code, data, _ = self.call('export', '--id', self.book.id, '--output', str(elsewhere))
        self.assertEqual(code, 0)
        self.assertEqual(data['counts']['exported'], 1)
        saved = json.loads(self.state_path.read_text('utf-8'))
        self.assertEqual(saved['settings'], self.state['settings'])
        self.assertEqual(len(saved['destinations']), 2)

    def test_missing_id_is_an_error_without_exporting_unselected_books(self):
        with patch.object(cli, 'scan', return_value=[self.book]), patch.object(cli, 'export') as export:
            code, data, _ = self.call('export', '--id', '12345678:999')
        self.assertEqual(code, 1)
        self.assertEqual(data['counts']['not_found'], 1)
        export.assert_not_called()

    def test_usage_errors_are_json_and_have_exit_code_two(self):
        for args in [('export',), ('export', '--all', '--jobs', '9'), ('scan', '--id', '../../bad')]:
            with self.subTest(args=args):
                code, data, _ = self.call(*args)
                self.assertEqual(code, 2)
                self.assertEqual(data['kind'], 'usage')

    def test_broken_state_is_not_overwritten(self):
        self.state_path.write_text('broken json', 'utf-8')
        code, data, _ = self.call('export', '--all')
        self.assertEqual(code, 1)
        self.assertEqual(data['kind'], 'state')
        self.assertEqual(self.state_path.read_text('utf-8'), 'broken json')

    def test_interrupt_cancels_queued_books_and_keeps_completed_history(self):
        other = library.Book('/data/12345678/books/2/0/', '其他', '', self.book.chapters, '', 'v1')
        release = threading.Event()
        def export(book, output):
            release.wait(3)
            return self.fake_export(book, output)
        def interrupt(futures):
            threading.Timer(0.2, release.set).start()
            raise KeyboardInterrupt
        with patch.object(cli, 'scan', return_value=[self.book, other]), \
                patch.object(cli, 'export', export), patch.object(cli, 'as_completed', interrupt):
            code, data, _ = self.call('export', '--all', '--jobs', '1')
        self.assertEqual(code, 130)
        self.assertEqual(data['counts']['exported'], 1)
        self.assertEqual(data['counts']['cancelled'], 1)
        saved = json.loads(self.state_path.read_text('utf-8'))['destinations'][str(self.output)]
        self.assertEqual(len(saved['exports']), 1)

    def test_writer_session_blocks_another_process_but_read_only_status_still_works(self):
        command = [sys.executable, str(Path(cli.__file__)), 'export', '--all', '--state', str(self.state_path)]
        with writer_session(self.state_path):
            result = subprocess.run(command, capture_output=True, encoding='utf-8', timeout=20)
            code, data, _ = self.call('status')
        self.assertEqual(result.returncode, 3)
        self.assertEqual(json.loads(result.stdout)['kind'], 'busy')
        self.assertEqual(code, 0)
        self.assertTrue(data['busy'])
        self.assertEqual(self.call('status')[1]['busy'], False)

    def test_scan_limits_work_to_the_selected_account(self):
        def entries(volume, path):
            return ['12345678', '87654321'] if path == library.DATABASES else ['books']
        disk = self.root / 'fixture.vhd'
        with patch.object(library, 'find_disk', return_value=disk), \
                patch.object(library, 'library', return_value=nullcontext(None)) as open_cache, \
                patch.object(library, 'entries', side_effect=entries), \
                patch.object(library, 'catalogue_snapshot', return_value=nullcontext('db')) as snapshot, \
                patch.object(library, 'catalogue', return_value=[self.book]) as catalogue:
            books = library.scan({self.book.id})
        self.assertEqual(books, [self.book])
        open_cache.assert_called_once_with(disk)
        snapshot.assert_called_once_with(library.DATABASES + '/12345678', disk)
        catalogue.assert_called_once_with(None, library.DATABASES + '/12345678', 'db', {'1'})

    def test_export_uses_the_desktop_cache_source_for_scanning_and_exporting(self):
        disk = self.root / 'Custom Cache' / 'data.vhd'
        self.state['settings']['cache_path'] = str(disk)
        self.state_path.write_text(json.dumps(self.state), 'utf-8')

        with patch.object(cli, 'scan', return_value=[self.book]) as scan, \
                patch.object(cli, 'export', side_effect=lambda book, output, **_: self.fake_export(book, output)) as export:
            code, data, _ = self.call('export', '--id', self.book.id)
        self.assertEqual(code, 0)
        self.assertEqual(data['counts']['exported'], 1)
        scan.assert_called_once_with({self.book.id}, cache_path=disk)
        export.assert_called_once_with(self.book, self.output, cache_path=disk)


if __name__ == '__main__':
    unittest.main()
