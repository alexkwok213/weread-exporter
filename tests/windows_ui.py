"""Exercise the real Tk interface with the same 300-book scenario as the Mac UI."""
from dataclasses import asdict
from pathlib import Path
import sys
import tempfile
import threading
import time
import tkinter as tk
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from win_desktop import App
from win_model import Model
from windows_model import fixture


class InterfaceTest(unittest.TestCase):
    def test_search_filters_row_actions_progress_and_stopping_with_300_books(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp).resolve()
            books = [fixture(n) for n in range(1, 301)]
            gate = threading.Event()

            def export(book, folder):
                gate.wait(5)
                path = folder / (book.id.split(':')[-1] + '.epub')
                path.write_bytes(b'test export')
                return path

            model = Model(output / 'state.json', scanner=lambda: books, exporter=export)
            model.output, model.auto = output, False
            for n, book in enumerate(books, 1):
                if n % 4 == 2:
                    path = output / f'{n}.epub'
                    path.write_bytes(b'old export')
                    model.destination['exports'][book.id] = dict(asdict(book), epub=str(path))
                if n % 4 == 3:
                    model.failures[book.id] = {'fingerprint': book.fingerprint, 'message': '测试失败详情'}
            root = tk.Tk()
            root.withdraw()
            try:
                app = App(root, model)
                model.scanning.result(timeout=3)
                model.tick()
                start = time.perf_counter()
                app.render()
                print(f'300-book interface rendered in {time.perf_counter()-start:.2f}s')
                self.assertEqual(len(app.row_widgets), 300)
                self.assertEqual(app.tabs['已导出'].cget('text'), '已导出  75')
                app.filter_var.set('导出失败')
                app.render()
                self.assertEqual(len(app.visible), 75)
                app.search_var.set('003 作者 3')
                self.assertEqual(len(app.visible), 1)
                book = app.visible[0]
                self.assertEqual(app.row_widgets[book.id][-1].cget('text'), '重试')
                app.select(book)
                self.assertIn('测试失败详情', app.detail.cget('text'))
                app.search_var.set('没有这本书')
                self.assertIsNotNone(app.empty)
                app.filter_var.set('已导出')
                app.search_var.set('')
                self.assertEqual(len(app.visible), 75)
                self.assertEqual(app.row_widgets[app.visible[0].id][-1].cget('text'), '查看文件')
                app.filter_var.set('待导出')
                app.limit_var.set('5')
                app.limit_changed()
                app.export_list()
                self.assertEqual(len(model.active), 5)
                self.assertEqual(model.total, 75)
                self.assertEqual(app.progress_row.winfo_manager(), 'pack')
                app.stop_batch()
                gate.set()
                deadline = time.monotonic() + 5
                while model.busy:
                    model.tick()
                    if time.monotonic() > deadline:
                        self.fail('UI export queue did not drain')
                    time.sleep(0.001)
                app.render()
                self.assertEqual(model.completed, 5)
                self.assertFalse(app.progress_row.winfo_manager())
                self.assertIn('已停止排队', app.message.cget('text'))
            finally:
                gate.set()
                model.pool.shutdown(wait=True)
                root.destroy()
