"""Mac/Windows behavior parity, including queues, automatic exports and history."""
from dataclasses import asdict
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from win_library import Book
from win_model import Model, FILTERS
from win_state import save_state


def fixture(n):
    return Book(f'/data/12345678/books/{n}/0/', f'测试书籍 {n:03}', f'作者 {n % 12}',
                [('正文', ['Text/1.html'])], '正文下载未完成' if n % 4 == 1 else '',
                'version1', 12 if n % 4 == 1 else 28, 28)


class ModelTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.output = self.root / 'output'
        self.output.mkdir()
        self.books = [fixture(n) for n in range(1, 301)]
        self.exported = []
        self.now = 1000

        def export(book, output):
            self.exported.append(book.id)
            path = output / (book.id.split(':')[-1] + '.epub')
            path.write_bytes(b'test EPUB')
            if book.id == '12345678:3':
                raise ValueError('测试配图失败')
            return path

        self.model = Model(self.root / 'state.json', scanner=lambda: self.books[:],
                           exporter=export, clock=lambda: self.now)
        self.addCleanup(lambda: self.model.pool.shutdown(wait=True))
        self.model.output, self.model.auto = self.output, False
        for book in self.books:
            if int(book.id.split(':')[-1]) % 4 == 2:
                path = self.output / (book.title + '.epub')
                path.write_bytes(b'previous export')
                self.model.destination['exports'][book.id] = dict(asdict(book), epub=str(path))
            if int(book.id.split(':')[-1]) % 4 == 3:
                self.model.failures[book.id] = {'fingerprint': book.fingerprint, 'message': '测试失败'}
        self.model.refresh()
        self.drain()

    def drain(self):
        deadline = time.monotonic() + 8
        while self.model.busy or self.model.batch_running:
            self.model.tick()
            if time.monotonic() > deadline:
                self.fail('Worker queue did not complete')
            time.sleep(0.001)

    def test_disjoint_categories_search_and_natural_sort(self):
        for category in FILTERS:
            self.assertEqual(len(self.model.query(category)), 300 if category == '全部' else 75)
        books = self.model.query()
        self.assertTrue(all(self.model.category(b) == '待导出' for b in books[:75]))
        self.assertTrue(all(b.exported for b in books[-75:]))
        result = self.model.query(search='003 作者 3')
        self.assertEqual([b.id for b in result], ['12345678:3'])
        self.assertFalse(self.model.query('已导出', '003'))
        self.books[0].title = 'Café 10'
        self.books[1].title = 'CAFÉ 2'
        self.assertEqual([b.title for b in self.model.query(search='cafe', sort='书名排序')], ['CAFÉ 2', 'Café 10'])

    def test_150_item_batch_deduplicates_and_preserves_one_failure(self):
        candidates = [b for b in self.model.books if b.ready and not b.exported]
        self.model.start_batch(candidates + candidates[:1])
        self.assertEqual(len(self.model.active), 3)
        self.drain()
        self.assertEqual(self.model.completed, 150)
        self.assertEqual(len(set(self.exported)), 150)
        self.assertEqual(len(self.exported), 150)
        self.assertEqual(sum(b.exported for b in self.model.books), 224)
        self.assertEqual(len(self.model.failures), 1)
        self.assertIn('1 本导出失败', self.model.error)
        self.model.refresh()
        self.drain()
        self.assertEqual(sum(b.exported for b in self.model.books), 224)

    def test_title_sort_accepts_non_decimal_unicode_digits(self):
        self.books[0].title = '፩'
        self.assertIn(self.books[0], self.model.query(sort='书名排序'))

    def test_local_addition_sort_puts_newest_cache_first(self):
        earlier, later = self.model.query('待导出')[:2]
        earlier.cached_at, later.cached_at = 100, 200
        ordered = self.model.query('待导出', sort='本机加入')
        self.assertEqual(ordered[:2], [later, earlier])
        self.assertEqual(ordered[-1].cached_at, 0)

    def test_recent_exports_follow_completion_order_and_survive_refresh(self):
        single, slower, faster = self.model.query('待导出')[:3]
        self.now = int(time.time()) + 60
        self.model.start_batch([single])
        self.drain()
        self.assertEqual(self.model.query(sort='最近导出')[0].id, single.id)
        self.assertEqual(self.model.query('已导出')[0].id, single.id)

        gate = threading.Event()
        self.addCleanup(gate.set)
        original = self.model.exporter

        def export(book, output):
            if book.id == slower.id and not gate.wait(3):
                raise TimeoutError('expected the other book to finish first')
            return original(book, output)

        self.model.exporter = export
        self.now += 1
        self.model.start_batch([slower, faster])
        self.model.active[faster.id][0].result(timeout=3)
        self.now += 1
        gate.set()
        self.drain()
        expected = [slower.id, faster.id, single.id]
        self.assertEqual([b.id for b in self.model.query(sort='最近导出')[:3]], expected)
        self.model.refresh()
        self.drain()
        self.assertEqual([b.id for b in self.model.query('已导出', sort='最近导出')[:3]], expected)
        reopened = Model(self.model.state_path)
        self.addCleanup(reopened.close)
        self.assertEqual([b.id for b in reopened.query(sort='最近导出')[:3]], expected)

    def test_older_exports_use_the_existing_file_time(self):
        earlier, later = self.model.query('已导出', sort='书名排序')[:2]
        newest = int(time.time()) + 60
        for book, timestamp in ((earlier, newest - 1), (later, newest)):
            self.model.destination['exports'][book.id].pop('exported_at', None)
            os.utime(book.output_file, (timestamp, timestamp))
        self.model.refresh()
        self.drain()
        self.assertEqual(self.model.query('已导出', sort='最近导出')[:2], [later, earlier])

    def test_completed_exports_retry_a_failed_history_write(self):
        books = self.model.query('待导出')[:2]
        self.model.start_batch(books)
        for future, _ in self.model.active.values():
            future.result(timeout=3)
        with patch('win_model.save_state', side_effect=PermissionError('测试文件暂时被占用')) as write:
            self.model.tick()
            write.assert_called_once()
            self.assertEqual(self.model.completed, 2)
            self.assertFalse(self.model.busy or self.model.batch_running)
            self.assertIn('测试文件暂时被占用', self.model.save_error)
            self.model.tick()
            write.assert_called_once()

        self.now += 2
        with patch('win_model.save_state', wraps=save_state) as write:
            self.model.tick()
            write.assert_called_once()
        self.assertEqual(self.model.save_error, '')
        reopened = Model(self.model.state_path)
        self.addCleanup(reopened.close)
        self.assertTrue({book.id for book in books} <= {book.id for book in reopened.books})

    def test_adjusting_concurrency_does_not_interrupt_active_work(self):
        gate = threading.Event()
        original = self.model.exporter
        self.addCleanup(gate.set)
        self.model.exporter = lambda b, o: (gate.wait(4), original(b, o))[1]
        self.model.set_limit(1)
        self.model.start_batch(self.model.books)
        self.assertEqual(len(self.model.active), 1)
        self.model.set_limit(5)
        self.assertEqual(len(self.model.active), 5)
        self.model.set_limit(2)
        self.assertEqual(len(self.model.active), 5)
        gate.set()
        self.drain()
        self.assertEqual(self.model.completed, 150)
        reopened = Model(self.model.state_path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.limit, 2)
        self.model.set_limit(0)
        self.assertEqual(self.model.limit, 1)
        self.model.set_limit(99)
        self.assertEqual(self.model.limit, 8)

    def test_stopping_queue_finishes_only_active_books(self):
        gate = threading.Event()
        original = self.model.exporter
        self.addCleanup(gate.set)
        self.model.exporter = lambda b, o: (gate.wait(4), original(b, o))[1]
        self.model.start_batch(self.model.books)
        self.model.stop_batch()
        self.assertTrue(self.model.batch_running)
        self.assertEqual(len(self.model.active), 3)
        gate.set()
        self.drain()
        self.assertEqual(self.model.completed, 3)
        self.assertEqual(len(self.exported), 3)
        self.assertIn('已停止排队', self.model.message)

    def test_pdf_auto_batch_and_format_switch(self):
        self.books = [fixture(2), fixture(4)]

        def export(book, output, output_format):
            path = output / (book.title + '.' + output_format)
            path.write_bytes(b'%PDF-')
            return path

        self.model.exporter = export
        self.model.auto = True
        self.model.set_format('pdf')
        self.drain()
        self.assertFalse(any(b.exported for b in self.model.books))
        self.model.refresh()
        self.drain()
        self.assertEqual(self.model.completed, 2)
        self.assertTrue(all(b.output_file.endswith('.pdf') for b in self.model.books))
        self.model.set_format('epub')
        self.drain()
        self.assertTrue(self.books[0].output_file.endswith('.epub'))
        self.assertFalse(self.books[1].exported)

    def test_auto_waits_for_stable_cache_and_obeys_retry_cooldown(self):
        self.model.previous.clear()
        self.model.auto = True
        self.model.refresh()
        self.drain()
        self.assertEqual(self.model.total, 0)
        self.model.refresh()
        self.drain()
        self.assertEqual(self.model.completed, 150)
        self.assertEqual(self.model.failed, 1)
        self.model.refresh()
        self.drain()
        self.assertEqual(len(self.exported), 150)
        self.now += 121
        self.model.refresh()
        self.drain()
        self.assertEqual(len(self.exported), 151)

    def test_history_remains_after_source_removed_and_is_scoped_to_output(self):
        self.model.books = []
        self.model._accept_scan([])
        self.assertEqual(len(self.model.books), 75)
        self.assertTrue(all(b.exported and not b.source_cached and not b.ready for b in self.model.books))
        Path(self.model.books[0].epub).unlink()
        self.model._accept_scan([])
        self.assertEqual(len(self.model.books), 74)
        self.model.set_output(self.root / 'elsewhere')
        self.drain()
        self.assertFalse(any(b.exported for b in self.model.books))
        self.assertFalse(self.model.failures)

    def test_updated_cache_clears_old_failure_and_export_status(self):
        for b in self.books:
            b.fingerprint = 'new version'
        self.model.refresh()
        self.drain()
        self.assertFalse(self.model.failures)
        self.assertFalse(any(b.exported for b in self.model.books))

    def test_export_warnings_survive_refresh_and_reopening(self):
        book = fixture(2)
        warnings = ['版权页背景引用失效，已使用默认背景']
        self.model.destination['exports'][book.id]['warnings'] = warnings
        self.model._accept_scan([book])
        self.assertIn(warnings[0], self.model.detail(book))
        reopened = Model(self.model.state_path)
        self.addCleanup(reopened.close)
        fresh = fixture(2)
        reopened._accept_scan([fresh])
        self.assertEqual(fresh.warnings, warnings)
        self.assertIn(warnings[0], reopened.detail(fresh))

    def test_existing_exports_appear_before_the_first_scan_finishes(self):
        self.model.save()
        removed = next(iter(self.model.destination['exports'].values()))
        Path(removed['epub']).unlink()
        reopened = Model(self.model.state_path)
        self.addCleanup(reopened.close)
        self.assertEqual(len(reopened.books), 74)
        self.assertTrue(all(b.exported and Path(b.epub).is_file() for b in reopened.books))
        self.assertFalse(reopened.busy)

    def test_permission_error_stops_queue_and_keeps_permission_message(self):
        def fail(book, output):
            if book.id == '12345678:3':
                raise PermissionError('测试授权失效')
            raise ValueError('其他失败')
        self.model.exporter = fail
        self.model.start_batch(self.model.books)
        self.drain()
        self.assertTrue(self.model.permission_needed)
        self.assertEqual(self.model.error, '测试授权失效')
        self.assertEqual(self.model.completed, 3)

    def test_settings_and_failure_details_survive_reopening(self):
        self.model.set_auto(True)
        self.model.set_limit(6)
        reopened = Model(self.model.state_path)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.output, self.output)
        self.assertTrue(reopened.auto)
        self.assertEqual(reopened.limit, 6)
        self.assertEqual(len(reopened.failures), 75)
