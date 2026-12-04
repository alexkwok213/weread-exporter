"""Windows regression tests. Run from the project root with the Windows dependencies."""
from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import win_library as w


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.book = w.Book('/books/123/0/', '书名', '作者', [('章节', ['Text/1.html'])], '')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name)
        volume = patch.object(w, 'library', return_value=nullcontext(None))
        volume.start()
        self.addCleanup(volume.stop)

    def test_existing_file_preserved_and_chapter_readable(self):
        old = self.output / '书名.epub'
        old.write_bytes(b'original')
        page = '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>标题</title></head><body>正文</body></html>'
        with patch.object(w, 'read', return_value=page.encode()):
            path = w.export(self.book, self.output)
        self.assertEqual(old.read_bytes(), b'original')
        with ZipFile(path) as z:
            self.assertIsNone(z.testzip())
            self.assertIn('正文', z.read('EPUB/Text/1.html').decode())
            self.assertIn(b'Text/1.html', z.read('EPUB/nav.xhtml'))
            opf = ET.fromstring(z.read('EPUB/content.opf'))
            item = opf.find(".//{*}item[@href='Text/1.html']")
            self.assertEqual(item.get('media-type'), 'application/xhtml+xml')

    def test_incomplete_book_cannot_publish(self):
        self.book.issue = '章节索引不完整'
        with self.assertRaises(ValueError):
            w.export(self.book, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_missing_image_cannot_publish(self):
        def read(_, path):
            if path.endswith('.html'):
                return b'<html><body><img src="../Images/1.jpg"/></body></html>'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read), self.assertRaises(FileNotFoundError):
            w.export(self.book, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_batch_skips_unavailable_and_continues_after_failure(self):
        unavailable = w.Book('/books/2/0/', '未下载', '', [], '无正文')
        other = w.Book('/books/3/0/', '另一本', '', self.book.chapters, '')
        with patch.object(w, 'export', side_effect=[ValueError('图片缺失'), 'ok.epub']) as save:
            paths, errors = w.export_all([self.book, unavailable, other], self.output)
        self.assertEqual(save.call_count, 2)
        self.assertEqual(paths, ['ok.epub'])
        self.assertEqual(errors, ['《书名》 图片缺失'])

    def test_asset_paths_stay_in_book(self):
        self.assertEqual(w.local_path('Text', '../Images/a.jpg'), 'Images/a.jpg')
        for ref in ('../../outside', '/outside', '%2e%2e/%2e%2e/outside', 'D:/x', '..\\x'):
            with self.assertRaises(ValueError):
                w.local_path('Text', ref)


if __name__ == '__main__':
    unittest.main()
