"""Missing decorative list images can fall back; required resources cannot."""
from pathlib import Path
import tempfile
import unittest
import zipfile
import export_core as core

class ListMarkerTest(unittest.TestCase):
    def export(self, root, style, *, stylesheet='style.css', body_class=''):
        book = root / '123/Books/1'
        (book / 'Text').mkdir(parents=True)
        (book / 'Styles').mkdir()
        (book / 'Styles' / stylesheet).write_text(style)
        (book / 'Text/ch.xhtml').write_text('<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Test</title><link href="../Styles/' + stylesheet + '"/></head><body class="' + body_class + '"><ul class="listStyleImg"><li>Keep this item</li></ul></body></html>')
        core.BOOKS = {'1': {'title': 'Test', 'author': '', 'publisher': '', 'chapters': [{'title': 'Test', 'level': 1, 'paths': ['Text/ch.xhtml']}]}}
        return core.export_book('1', book.parent, root / 'output', root / 'cache')

    def test_missing_list_marker_uses_css_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.export(Path(tmp), '.listStyleImg {list-style-type: square; list-style-image: url(../Images/list.png); color: red;}')
            with zipfile.ZipFile(result['epub']) as z:
                css = z.read('OEBPS/Styles/style.css')
                self.assertIn(b'list-style-image: none', css)
                self.assertIn(b'list-style-type: square', css)
                self.assertIn(b'Keep this item', z.read('OEBPS/Text/ch.xhtml'))
            self.assertEqual(result['normalized_missing_list_images'], 1)

    def test_missing_image_in_unreferenced_simple_class_rule_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = self.export(Path(tmp), '.unused {background-image: url(../Images/missing.jpg);} .listStyleImg {color:red;}')
            with zipfile.ZipFile(result['epub']) as z:
                css = z.read('OEBPS/Styles/style.css')
                self.assertNotIn(b'missing.jpg', css)
                self.assertIn(b'.listStyleImg {color:red;}', css)
            self.assertEqual(result['normalized_unused_css_rules'], 1)

    def test_generated_page_background_uses_unadorned_page_when_image_is_missing(self):
        page_class = 'uid-11111111-2222-4333-8444-555555555555'
        css = ('/* Background references for individual pages */\r\n'
               f'.{page_class} {{ background-image: url("../Images/missing.png"); }}\r\n'
               'body {color: #123456;}')
        with tempfile.TemporaryDirectory() as tmp:
            result = self.export(Path(tmp), css, stylesheet='background_styles.css', body_class=page_class)
            with zipfile.ZipFile(result['epub']) as archive:
                style = archive.read('OEBPS/Styles/background_styles.css')
                self.assertIn(b'background-image: none', style)
                self.assertNotIn(b'missing.png', style)
                self.assertIn(b'color: #123456', style)
                self.assertIn(b'Keep this item', archive.read('OEBPS/Text/ch.xhtml'))
            self.assertTrue(result['warning'])

    def test_missing_image_in_used_class_is_still_blocked(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, 'Missing stylesheet resource'):
            self.export(Path(tmp), '.listStyleImg {background-image: url(../Images/required.png);}')

    def test_multiline_grouped_or_descendant_selectors_remain_strict(self):
        for selector in ('.listStyleImg,\n.unused', '.listStyleImg\n.unused'):
            with self.subTest(selector=selector), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(ValueError, 'Missing stylesheet resource'):
                    self.export(Path(tmp), selector + ' {background-image:url(../Images/required.png);color:red;}\nli {font-size:18pt;}')

    def test_missing_background_image_is_still_blocked(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(ValueError, 'Missing stylesheet resource'):
            self.export(Path(tmp), 'body {background-image: url(../Images/required.png);}')

if __name__ == '__main__':
    unittest.main()
