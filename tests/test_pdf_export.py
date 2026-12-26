"""Regression tests for staging the HTML that Chrome prints."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from pdf_export import merge_pdf_parts, render_pdf


class PDFExportTest(unittest.TestCase):
    def render(self, folder):
        chapter = b'<html><body><img src="image.png"/><img src="image.png"/></body></html>'
        with patch('pdf_export.CHROME', Path(sys.executable)):
            return render_pdf(Path(folder), 'Test', ['chapter.xhtml'],
                              {'chapter.xhtml': chapter, 'image.png': b'image bytes'},
                              {'image.png': 'image/png'})

    @unittest.skipUnless(Path('/Applications/Google Chrome.app').exists(), 'requires Chrome')
    def test_cover_fills_its_own_page_before_contents(self):
        from pypdf import PdfReader

        with tempfile.TemporaryDirectory() as tmp:
            pdf = render_pdf(Path(tmp), 'Test', ['cover.xhtml', 'nav.xhtml'], {
                'cover.xhtml': b'<html><body><p><img src="cover.svg"/></p></body></html>',
                'cover.svg': b'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="500">'
                             b'<rect width="300" height="500"/></svg>',
                'nav.xhtml': b'<html><body><h1>Contents</h1></body></html>',
            }, {'cover.svg': 'image/svg+xml'}, cover_page='cover.xhtml')
            cover, contents = PdfReader(pdf).pages
            self.assertAlmostEqual(float(cover.mediabox.width / cover.mediabox.height), 0.6, places=2)
            self.assertEqual(cover.extract_text(), '')
            self.assertIn('Contents', contents.extract_text())
            self.assertAlmostEqual(float(contents.mediabox.height), 842, delta=1)

    def test_repeated_images_share_a_local_file(self):
        def print_pdf(chrome, document, pdf):
            html = document.read_text()
            self.assertNotIn('data:image/png;base64,', html)
            images = list((folder / 'images').iterdir())
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0].read_bytes(), b'image bytes')
            self.assertEqual(html.count(f'src="images/{images[0].name}"'), 2)
            pdf.write_bytes(b'%PDF-')

        with tempfile.TemporaryDirectory() as tmp, patch('pdf_export.print_pdf', side_effect=print_pdf):
            folder = Path(tmp)
            self.assertEqual(self.render(folder), folder / 'book.pdf')

    def test_timeout_reports_printing_timeout(self):
        with tempfile.TemporaryDirectory() as tmp, patch(
            'pdf_export.print_pdf', side_effect=subprocess.TimeoutExpired('chrome', 300)
        ):
            with self.assertRaisesRegex(RuntimeError, 'PDF 渲染超时'):
                self.render(tmp)


    def test_large_book_prints_sections_in_order_and_merges_them(self):
        documents = []

        def print_pdf(chrome, document, pdf):
            documents.append(document.read_text())
            pdf.write_bytes(b'%PDF-')

        with tempfile.TemporaryDirectory() as tmp, \
             patch('pdf_export.CHROME', Path(sys.executable)), \
             patch('pdf_export.PDF_PART_SECTIONS', 1, create=True), \
             patch('pdf_export.PDF_SPLIT_BYTES', 1, create=True), \
             patch('pdf_export.print_pdf', side_effect=print_pdf), \
             patch('pdf_export.merge_pdf_parts', create=True) as merge:
            folder = Path(tmp)
            merge.side_effect = lambda parts, output: output.write_bytes(b'%PDF-')
            book = render_pdf(folder, 'Test', ['1.xhtml', '2.xhtml'], {
                '1.xhtml': b'<html><body><p>First</p></body></html>',
                '2.xhtml': b'<html><body><p>Second</p></body></html>',
            }, {})
            self.assertEqual(book, folder / 'book.pdf')
            self.assertEqual(len(documents), 2)
            self.assertIn('First', documents[0])
            self.assertNotIn('Second', documents[0])
            self.assertIn('Second', documents[1])
            merge.assert_called_once()


    def test_merge_keeps_each_pdf_page_in_order(self):
        from pypdf import PdfReader, PdfWriter

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            parts = []
            for width in (200, 300):
                writer = PdfWriter()
                writer.add_blank_page(width=width, height=400)
                part = folder / f'{width}.pdf'
                writer.write(part)
                parts.append(part)
            result = folder / 'book.pdf'
            merge_pdf_parts(parts, result)
            self.assertEqual([page.mediabox.width for page in PdfReader(result).pages], [200, 300])


if __name__ == '__main__':
    unittest.main()
