"""Check WebView2's library commands against existing Windows export records."""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from win_model import Model
from text_export import write_text_book
from win_state import destination_for, save_state
from win_webview import LibraryView
from windows_model import fixture


class WebViewLibraryTest(unittest.TestCase):
    def test_legacy_history_remains_searchable_and_opens_the_original_export(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            path = folder / 'desktop_state.json'
            epub = folder / '既有导出.epub'
            epub.write_bytes(b'legacy export')
            book = fixture(6)
            book.set_export(epub, exported_at=10)
            state = {'settings': {'output': str(folder), 'auto': False, 'limit': 5}}
            destination_for(state, folder, 'epub')['exports'][book.id] = book.export_record()
            save_state(path, state)
            original = path.read_bytes()
            model = Model(path, scanner=lambda: [])
            self.addCleanup(model.close)
            library = LibraryView(model)
            library.set_query({'category': '已导出', 'search': book.author, 'sort': '最近导出'})
            view = library.snapshot()
            self.assertEqual((view['total'], view['exported'], view['auto'], view['limit']), (1, 1, False, 5))
            self.assertEqual(view['books'][0]['action'], '查看文件')
            self.assertEqual(Path(library.row_action(book.id)), epub)
            self.assertEqual(epub.read_bytes(), b'legacy export')
            self.assertEqual(path.read_bytes(), original)

    def test_batch_uses_the_filtered_list_and_saves_to_the_selected_format(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp).resolve()
            path = folder / 'desktop_state.json'
            books = [fixture(2), fixture(3), fixture(5)]

            def export_sample(book, output, *, output_format):
                self.assertEqual(output_format, 'markdown')
                chapter = ElementTree.fromstring('<body><p>测试正文</p></body>')
                return write_text_book(output, book.title, book.author, [('1.html', '正文', chapter)], {}, output_format)

            model = Model(path, scanner=lambda: books[:], exporter=export_sample)
            self.addCleanup(model.close)
            model.output, model.auto = folder, False
            model.set_format('markdown')
            self.drain(model)
            library = LibraryView(model)
            library.set_query({'category': '待导出', 'search': '002', 'sort': '书名排序'})
            self.assertEqual(library.snapshot()['candidates'], 1)
            library.export_list()
            self.drain(model)
            self.assertFalse(library.snapshot()['books'])
            model.close()

            restored = Model(path, scanner=lambda: [])
            self.addCleanup(restored.close)
            view = LibraryView(restored).snapshot()
            self.assertEqual(view['format'], 'markdown')
            self.assertEqual([row['id'] for row in view['books']], [books[0].id])
            self.assertEqual([file.stem for file in folder.rglob('*.md')], [books[0].title])

    def drain(self, model):
        deadline = time.monotonic() + 5
        while model.busy or model.batch_running:
            model.tick()
            if time.monotonic() >= deadline:
                self.fail('The Windows export queue did not finish')
            time.sleep(.01)
