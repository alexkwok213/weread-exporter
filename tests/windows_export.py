"""Windows regression tests. Run from the project root with the Windows dependencies."""
from contextlib import nullcontext
from concurrent.futures import ThreadPoolExecutor
import base64
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile, BadZipFile
from xml.etree import ElementTree as ET
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import win_library as w
from win_crypto import decode_package


# Synthetic ZipCrypto ZIP wrapped with the Android AES password header. Contains
# no account data or copyrighted book text. Account identifier is 12345678.
PACKAGE = base64.b64decode(
    'o0T+QAAAAAEAAAABAAAAIASbav8whgobEJLJUI1Z2p7vLhqreGKlMUY+443Pk8/lAAAAA'
    'AAAAL1QSwMEFAABAAAAAAAAAKqEh1Q3AAAAKwAAABIAAABUZXh0L2NoYXB0ZXIueGh0bWwZ'
    'Vn5mW+iU0cLYqLG+vz4W28nXJQ4yKeh4XJMaUuZIPCZilRTRI/1ZXc4EAhwd32WeKLh/'
    'wjcAUEsBAhQAFAABAAAAAAAAAKqEh1Q3AAAAKwAAABIAAAAAAAAAAAAAAAAAAAAAAFRleHQv'
    'Y2hhcHRlci54aHRtbFBLBQYAAAAAAQABAEAAAABnAAAAAAA='
)
PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.book = w.Book('/books/123/0/', '书名', '作者', [('章节', ['Text/1.html'])], '')
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.output = Path(self.tmp.name)
        disk = patch.object(w, 'find_disk', return_value=self.output / 'fixture.vhd')
        disk.start()
        self.addCleanup(disk.stop)
        volume = patch.object(w, 'library', return_value=nullcontext(None))
        volume.start()
        self.addCleanup(volume.stop)
        files = patch.object(w, 'archives', return_value=[])
        files.start()
        self.addCleanup(files.stop)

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

    def test_pdf_retries_chrome_when_edge_cannot_print(self):
        import pdf_export
        browsers = []
        pdf = self.output / 'book.pdf'

        def print_book(args, **kwargs):
            browsers.append(Path(args[0]).name)
            pdf.write_bytes(b'incomplete' if len(browsers) == 1 else b'%PDF-')

        with patch.object(Path, 'is_file', return_value=True), \
                patch.dict('os.environ', {'ProgramFiles(x86)': str(self.output), 'ProgramFiles': '', 'LOCALAPPDATA': ''}), \
                patch.object(pdf_export.subprocess, 'run', side_effect=print_book):
            pdf_export.print_windows_pdf(self.output / 'book.html', pdf)
        self.assertEqual(browsers, ['msedge.exe', 'chrome.exe'])
        self.assertEqual(pdf.read_bytes(), b'%PDF-')

    def test_missing_browser_does_not_publish_pdf(self):
        with patch.object(w, 'read', return_value=b'<html><body>Text</body></html>'), \
                patch.dict('os.environ', {'ProgramFiles(x86)': '', 'ProgramFiles': '', 'LOCALAPPDATA': ''}):
            with self.assertRaisesRegex(RuntimeError, 'Edge.*Chrome'):
                w.export(self.book, self.output, 'pdf')
        self.assertFalse(list(self.output.iterdir()))

    def test_pdf_prints_full_cover_linked_contents_text_and_picture(self):
        from pypdf import PdfReader
        self.book.chapters = [('Cover', ['Text/cover.xhtml']), ('Chapter', ['Text/1.html'])]
        files = {
            'Text/cover.xhtml': b'<html><body><img src="../Images/cover.svg"/></body></html>',
            'Images/cover.svg': b'<svg xmlns="http://www.w3.org/2000/svg" width="300" height="500">'
                                b'<rect width="300" height="500"/></svg>',
            'Text/1.html': b'<html><body><p>Searchable body</p><img src="../Images/inside.png"/></body></html>',
            'Images/inside.png': PNG,
        }
        old = self.output / (self.book.title + '.pdf')
        old.write_bytes(b'previous')
        with patch.object(w, 'read', side_effect=lambda _, path: files[path.removeprefix(self.book.root)]):
            path = w.export(self.book, self.output, 'pdf')
        self.assertEqual(old.read_bytes(), b'previous')
        self.assertEqual(path.suffix, '.pdf')
        reader = PdfReader(path)
        cover, contents = reader.pages[:2]
        self.assertAlmostEqual(float(cover.mediabox.width / cover.mediabox.height), .6, places=2)
        self.assertFalse(cover.extract_text().strip())
        self.assertAlmostEqual(float(contents.mediabox.height), 842, delta=1)
        self.assertIn('Chapter', contents.extract_text())
        self.assertIn('Searchable body', contents.extract_text())
        self.assertTrue(contents['/Resources']['/XObject'])
        anchors = reader.named_destinations
        targets = [reader.get_destination_page_number(anchors[a.get_object()['/Dest']])
                   for a in contents['/Annots']]
        self.assertEqual(targets[:2], [0, 1])

    def test_pdf_txt_book_with_generated_cover_and_split_render(self):
        from pypdf import PdfReader
        self.book.format, self.book.cover = 'txt', 'https://example.com/book.png'
        with patch.object(w, 'read', return_value=b'First line\nSecond line'), \
                patch.object(w, 'urlopen', return_value=io.BytesIO(PNG)), \
                patch('pdf_export.PDF_SPLIT_BYTES', 1), patch('pdf_export.PDF_PART_SECTIONS', 2):
            path = w.export(self.book, self.output, 'pdf')
        reader = PdfReader(path)
        self.assertEqual(len(reader.pages), 3)
        self.assertIn('First line', reader.pages[-1].extract_text())

    def test_native_markdown_and_txt_keep_chapter_order_and_picture_captions(self):
        self.book.chapters.append(('附录', ['Text/2.html']))
        sources = {
            'Text/1.html': ('<html><head><link href="../Styles/absent.css"/></head>'
                            '<body><h1>章节</h1><p>正文内容，<a href="2.html#note">见注释</a>。</p>'
                            '<figure><img src="../Images/chart.png" alt="原图"/><figcaption>原书图注</figcaption></figure>'
                            '<table><tr><th>年份</th><th>金额</th></tr><tr><td>2026</td><td>300</td></tr></table>'
                            '</body></html>').encode(),
            'Text/2.html': '<html><body><p id="note">附录正文</p></body></html>'.encode(),
            'Images/chart.png': PNG,
        }

        def read(_, path):
            return sources[path.removeprefix(self.book.root)]

        old = self.output / '书名.epub'
        old.write_bytes(b'original')
        self.book.cover = 'https://example.invalid/cover.png'
        with patch.object(w, 'read', read), patch.object(w.epub, 'write_epub', side_effect=AssertionError):
            with patch.object(w, 'cover_image', return_value=(PNG, '.png')), ThreadPoolExecutor(2) as pool:
                first = pool.submit(w.export, self.book, self.output, 'markdown')
                second = pool.submit(w.export, self.book, self.output, 'markdown')
                markdown, repeated = first.result(), second.result()
            with patch.object(w, 'cover_image', side_effect=AssertionError):
                plain = w.export(self.book, self.output, 'txt')

        self.assertNotEqual(markdown.parent, repeated.parent)
        self.assertEqual(old.read_bytes(), b'original')
        self.assertEqual(list(self.output.glob('*.epub')), [old])
        markdown_body = markdown.read_text('utf-8')
        self.assertTrue(markdown_body.startswith('# 书名\n\n作者 作者'))
        self.assertLess(markdown_body.index('## 章节'), markdown_body.index('## 附录'))
        self.assertIn('[见注释](#chapter-3-2)', markdown_body)
        self.assertIn('![原图](images/0002.png)', markdown_body)
        self.assertIn('原书图注', markdown_body)
        self.assertIn('| 2026 | 300 |', markdown_body)
        self.assertEqual((markdown.parent / 'images/0001.png').read_bytes(), PNG)
        self.assertEqual((markdown.parent / 'images/0002.png').read_bytes(), PNG)
        plain_body = plain.read_text('utf-8')
        self.assertIn('2026\t300', plain_body)
        self.assertIn('原书图注', plain_body)
        self.assertNotIn('images/', plain_body)
        self.assertLess(plain_body.index('正文内容'), plain_body.index('附录正文'))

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

    def test_internal_named_entities_become_standalone_xhtml(self):
        page = '<!DOCTYPE html [<!ENTITY nbsp "&#160;">]><html><head><title>Title</title></head><body>A&nbsp;B</body></html>'
        with patch.object(w, 'read', return_value=page.encode()):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            dom = ET.fromstring(z.read('EPUB/Text/1.html'))
            self.assertEqual(dom.find('.//body').text, 'A\u00a0B')

    def test_orphan_closing_tags_preserve_all_body_text(self):
        page = '<html><body>Heading</span><p>Paragraph</p></p>Tail</body></html></body></html>'
        with patch.object(w, 'read', return_value=page.encode()):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            dom = ET.fromstring(z.read('EPUB/Text/1.html'))
            self.assertEqual(''.join(dom.find('.//body').itertext()), 'HeadingParagraphTail')

    def test_misnested_or_truncated_markup_is_still_rejected(self):
        for page in ('<html><body><p><span>Text</p></span></body></html>',
                     '<html><body>Text</span>'):
            with self.subTest(page=page), patch.object(w, 'read', return_value=page.encode()), \
                    self.assertRaises(ET.ParseError):
                w.export(self.book, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_missing_list_marker_uses_css_fallback(self):
        def read(_, path):
            if path.endswith('.html'):
                return b'<html><head><link href="../Styles/main.css"/></head><body><ul><li>Text</li></ul></body></html>'
            if path.endswith('.css'):
                return b'ul {list-style-type: disc; list-style-image: url(../Images/list.png)}'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            css = z.read('EPUB/Styles/main.css')
            self.assertIn(b'list-style-image: none', css)
            self.assertIn(b'list-style-type: disc', css)

    def test_unused_simple_class_with_missing_background_is_removed(self):
        def read(_, path):
            if path.endswith('.html'):
                return b'<html><head><link href="../Styles/main.css"/></head><body class="used"><!-- retained comment -->Text</body></html>'
            if path.endswith('.css'):
                return b'/* comment */ .unused {background:url(../Images/missing.jpg)} .used {color:red}'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            css = z.read('EPUB/Styles/main.css')
            self.assertNotIn(b'missing.jpg', css)
            self.assertIn(b'.used {color:red}', css)

    def test_class_used_in_later_chapter_keeps_missing_image_strict(self):
        self.book.chapters.append(('Later', ['Text/2.html']))
        def read(_, path):
            if path.endswith('1.html'):
                return b'<html><head><link href="../Styles/main.css"/></head><body>First</body></html>'
            if path.endswith('2.html'):
                return b'<html><body class="later">Later</body></html>'
            if path.endswith('.css'):
                return b'.later {background:url(../Images/missing.jpg)}'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read), self.assertRaises(FileNotFoundError):
            w.export(self.book, self.output)

    def test_renamed_chapters_relink_unique_footnote_anchors(self):
        self.book.chapters.append(('Notes', ['Text/2.html']))
        def read(_, path):
            if path.endswith('1.html'):
                return b'<html><body><a id="back" href="part0005.html#note">Reference</a></body></html>'
            return b'<html><body><p id="note">Note text</p><a href="part0001.html#back">Back</a></body></html>'
        with patch.object(w, 'read', read):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            first = ET.fromstring(z.read('EPUB/Text/1.html'))
            second = ET.fromstring(z.read('EPUB/Text/2.html'))
            self.assertEqual(first.find('.//a').get('href'), '2.html#note')
            self.assertEqual(second.find('.//a').get('href'), '1.html#back')
            self.assertEqual(second.find('.//p').text, 'Note text')

    def test_missing_copyright_body_background_is_reported_with_complete_text(self):
        self.book.chapters = [('版权页', ['Text/copyright.xhtml'])]
        def read(_, path):
            if path.endswith('.xhtml'):
                return b'<html><body style="background-image:url(../Images/copyright.jpg)"><p>Copyright text</p></body></html>'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read):
            path = w.export(self.book, self.output)
        self.assertEqual(self.book.warnings, ['版权页背景引用失效，已使用默认背景'])
        with ZipFile(path) as z:
            dom = ET.fromstring(z.read('EPUB/Text/copyright.xhtml'))
            self.assertEqual(''.join(dom.find('.//body').itertext()), 'Copyright text')
            self.assertEqual(dom.find('.//body').get('style'), 'background-image:none')

    def test_other_pages_cannot_discard_missing_backgrounds(self):
        def read(_, path):
            if path.endswith('.html'):
                return b'<html><body style="background-image:url(../Images/missing.jpg)">Body</body></html>'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read), self.assertRaises(FileNotFoundError):
            w.export(self.book, self.output)
        self.assertEqual(self.book.warnings, [])

    def test_client_missing_source_notice_allows_stylesheet_fallback_with_warning(self):
        def read(_, path):
            if path.endswith('Text/ErrLossFileSourcePre.html'):
                return b'<html><body>Client source notice</body></html>'
            if path.endswith('.html'):
                return b'<html><head><link href="../style.css"/></head><body>All body text</body></html>'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read):
            path = w.export(self.book, self.output)
        self.assertEqual(self.book.warnings, ['原缓存缺少样式文件，已使用阅读器默认排版'])
        with ZipFile(path) as z:
            self.assertEqual(z.read('EPUB/style.css'), b'')
            self.assertIn(b'All body text', z.read('EPUB/Text/1.html'))

    def test_missing_stylesheet_without_client_source_notice_is_still_blocked(self):
        def read(_, path):
            if path.endswith('Text/1.html'):
                return b'<html><head><link href="../style.css"/></head><body>Body</body></html>'
            raise FileNotFoundError(path)
        with patch.object(w, 'read', read), self.assertRaises(FileNotFoundError):
            w.export(self.book, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_scripts_and_complex_selectors_keep_missing_images_strict(self):
        for selector, script in [('.unused,\n.used', ''), ('.used\n.unused', ''),
                                 ('.unused', '<script>run()</script>')]:
            with self.subTest(selector=selector, script=script):
                def read(_, path):
                    if path.endswith('.html'):
                        return ('<html><head><link href="../Styles/main.css"/></head><body class="used">' + script + '</body></html>').encode()
                    if path.endswith('.css'):
                        return (selector + ' {background:url(../Images/missing.jpg)}').encode()
                    raise FileNotFoundError(path)
                with patch.object(w, 'read', read), self.assertRaises(FileNotFoundError):
                    w.export(self.book, self.output)

    def test_batch_skips_unavailable_and_continues_after_failure(self):
        unavailable = w.Book('/books/2/0/', '未下载', '', [], '无正文')
        other = w.Book('/books/3/0/', '另一本', '', self.book.chapters, '')
        with patch.object(w, 'export', side_effect=[ValueError('图片缺失'), 'ok.epub']) as save:
            paths, errors = w.export_all([self.book, unavailable, other], self.output)
        self.assertEqual(save.call_count, 2)
        self.assertEqual(paths, ['ok.epub'])
        self.assertEqual(errors, ['《书名》 图片缺失'])

    def test_encrypted_book_exports_without_unpacked_chapters(self):
        self.book.root = '/data/12345678/books/123/0/'
        self.book.chapters = [('章节', ['Text/chapter.xhtml'])]
        with patch.object(w, 'archives', return_value=[('1.res', PACKAGE)]):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            self.assertIn(b'synthetic chapter', z.read('EPUB/Text/chapter.xhtml'))

    def test_css_background_images_are_embedded(self):
        def read(_, path):
            if path.endswith('.html'):
                return b'<html><head><link href="../Styles/main.css"/></head><body><p>Text</p></body></html>'
            if path.endswith('.css'):
                return b'body {background:url("../Images/background.jpg")}'
            return b'\xff\xd8image'
        with patch.object(w, 'read', read):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            self.assertEqual(z.read('EPUB/Images/background.jpg'), b'\xff\xd8image')

    def test_remote_image_placeholder_suffix_is_removed(self):
        clean = 'https://res.weread.qq.com/wrepub/example.png'
        page = '<html><body><img src="' + clean + '&amp;xxxxxxxx"/></body></html>'
        with patch.object(w, 'read', return_value=page.encode()), \
                patch.object(w, 'urlopen', return_value=io.BytesIO(PNG)) as fetch:
            path = w.export(self.book, self.output)
        fetch.assert_called_once_with(clean, timeout=15)
        with ZipFile(path) as z:
            self.assertEqual(z.read('EPUB/pictures/example.png'), PNG)
            self.assertNotIn(b'https://', z.read('EPUB/Text/1.html'))

    def test_local_image_url_pointer_embeds_real_bytes_and_media_type(self):
        url = 'https://res.weread.qq.com/wrepub/epub_1_1'
        def read(_, path):
            if path.endswith('.html'):
                return b'<html><body><img src="../Images/picture.png"/></body></html>'
            return url.encode()
        with patch.object(w, 'read', read), patch.object(w, 'urlopen', return_value=io.BytesIO(PNG)) as fetch:
            path = w.export(self.book, self.output)
        fetch.assert_called_once_with(url, timeout=15)
        with ZipFile(path) as z:
            self.assertEqual(z.read('EPUB/Images/picture.png'), PNG)
            opf = ET.fromstring(z.read('EPUB/content.opf'))
            self.assertEqual(opf.find('.//{*}item[@href="Images/picture.png"]').get('media-type'), 'image/png')

    def test_remote_image_without_extension_has_explicit_media_type(self):
        url = 'https://res.weread.qq.com/wrepub/epub_1_1'
        page = ('<html><body><img src="' + url + '"/></body></html>').encode()
        with patch.object(w, 'read', return_value=page), patch.object(w, 'urlopen', return_value=io.BytesIO(PNG)):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            opf = ET.fromstring(z.read('EPUB/content.opf'))
            self.assertEqual(opf.find('.//{*}item[@href="pictures/epub_1_1"]').get('media-type'), 'image/png')

    def test_local_image_media_type_uses_bytes_instead_of_extension(self):
        def read(_, path):
            if path.endswith('.html'):
                return b'<html><body><img src="../Images/picture.jpg"/></body></html>'
            return PNG
        with patch.object(w, 'read', read):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            opf = ET.fromstring(z.read('EPUB/content.opf'))
            self.assertEqual(opf.find('.//{*}item[@href="Images/picture.jpg"]').get('media-type'), 'image/png')

    def test_image_pointer_cannot_fetch_an_unrelated_host(self):
        def read(_, path):
            return (b'<html><body><img src="../Images/picture.png"/></body></html>'
                    if path.endswith('.html') else b'https://example.com/image.png')
        with patch.object(w, 'read', read), patch.object(w, 'urlopen') as fetch, self.assertRaises(ValueError):
            w.export(self.book, self.output)
        fetch.assert_not_called()

    def test_txt_chapters_export_to_xhtml_with_a_complete_toc(self):
        self.book.format = 'txt'
        self.book.chapters = [('第一章', ['123_1_o']), ('第二章', ['123_2_o'])]
        text = '正文 & <原样保留>\r\n第二段'
        with patch.object(w, 'read', return_value=text.encode('utf-8')):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            for n in (1, 2):
                dom = ET.fromstring(z.read(f'EPUB/123_{n}_o.xhtml'))
                self.assertEqual(dom.find('.//{*}pre').text, text.replace('\r\n', '\n'))
            nav = ET.fromstring(z.read('EPUB/nav.xhtml'))
            self.assertEqual([a.get('href') for a in nav.findall('.//{*}a')], ['123_1_o.xhtml', '123_2_o.xhtml'])

    def test_changed_source_does_not_publish_an_outdated_export(self):
        self.book.fingerprint = 'older source'
        with patch.object(w, 'read', return_value=b'<html><body>Updated</body></html>'):
            with self.assertRaisesRegex(ValueError, '下载内容发生变化'):
                w.export(self.book, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_existing_cover_page_gets_epub3_and_legacy_cover_markers(self):
        self.book.chapters = [('封面', ['Text/cover.xhtml']), ('正文', ['Text/1.html'])]
        def read(_, path):
            if path.endswith('cover.xhtml'):
                return b'<html xmlns="http://www.w3.org/1999/xhtml"><body><img src="../Images/cover.png"/></body></html>'
            if path.endswith('.png'):
                return PNG
            return b'<html><body><p>Body stays intact</p></body></html>'
        with patch.object(w, 'read', read), patch.object(w, 'urlopen') as download:
            path = w.export(self.book, self.output)
        download.assert_not_called()
        with ZipFile(path) as z:
            opf = ET.fromstring(z.read('EPUB/content.opf'))
            covers = [i for i in opf.findall('.//{*}item') if 'cover-image' in i.get('properties', '').split()]
            self.assertEqual(len(covers), 1)
            self.assertEqual(covers[0].get('href'), 'Images/cover.png')
            page = ET.fromstring(z.read('EPUB/Text/cover.xhtml'))
            self.assertIn('object-fit: contain', page.find('.//{*}style').text)
            self.assertIsNotNone(page.find('{*}body/{*}div/{*}img'))
            self.assertEqual(opf.find('.//{*}meta[@name="cover"]').get('content'), covers[0].get('id'))
            self.assertEqual(opf.find('.//{*}reference[@type="cover"]').get('href'), 'Text/cover.xhtml')
            self.assertEqual(len(opf.findall('.//{*}itemref')), 2)

    def test_txt_metadata_cover_is_embedded_and_has_a_cover_page(self):
        self.book.format, self.book.cover = 'txt', 'https://example.com/book.png'
        with patch.object(w, 'read', return_value='完整正文'.encode()), \
                patch.object(w, 'urlopen', return_value=io.BytesIO(PNG)):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            opf = ET.fromstring(z.read('EPUB/content.opf'))
            cover = opf.find('.//{*}item[@properties="cover-image"]')
            self.assertEqual(cover.get('media-type'), 'image/png')
            self.assertEqual(z.read('EPUB/' + cover.get('href')), PNG)
            self.assertEqual(opf.find('.//{*}meta[@name="cover"]').get('content'), cover.get('id'))
            self.assertEqual(len(opf.findall('.//{*}itemref')), 2)
            page = ET.fromstring(z.read('EPUB/_weread/cover.xhtml'))
            self.assertEqual(page.find('.//{*}img').get('src'), 'cover.png')
            self.assertIn('object-fit: contain', page.find('.//{*}style').text)
            self.assertIsNotNone(page.find('{*}body/{*}div/{*}img'))
            self.assertNotEqual(opf.find('.//{*}itemref').get('linear'), 'no')
            self.assertIn('完整正文', z.read('EPUB/Text/1.html.xhtml').decode())

    def test_cover_with_caption_keeps_its_layout(self):
        self.book.chapters = [('Cover', ['cover.xhtml'])]
        cover = b'<html><body><img src="image.png"/><p>Author</p></body></html>'
        with patch.object(w, 'read', side_effect=lambda _, path: PNG if path.endswith('.png') else cover):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            page = ET.fromstring(z.read('EPUB/cover.xhtml'))
            self.assertIsNone(page.find('.//{*}style'))
            self.assertEqual(page.find('.//{*}p').text, 'Author')

    def test_catalogue_cover_replaces_a_placeholder_in_the_original_cover_page(self):
        self.book.cover = 'https://example.com/real-cover.png'
        self.book.chapters = [('封面', ['Text/cover.xhtml'])]
        def read(_, path):
            if path.endswith('.png'):
                return PNG
            return b'<html><body><img src="../Images/placeholder.png"/></body></html>'
        with patch.object(w, 'read', read), patch.object(w, 'urlopen', return_value=io.BytesIO(PNG)):
            path = w.export(self.book, self.output)
        with ZipFile(path) as z:
            opf = ET.fromstring(z.read('EPUB/content.opf'))
            self.assertEqual(opf.find('.//{*}item[@properties="cover-image"]').get('href'), '_weread/cover.png')
            cover = ET.fromstring(z.read('EPUB/Text/cover.xhtml'))
            self.assertEqual(cover.find('.//{*}img').get('src'), '../_weread/cover.png')
            self.assertEqual(len(opf.findall('.//{*}itemref')), 1)

    def test_catalogue_cover_replaces_missing_or_remote_cover_images(self):
        self.book.cover = 'https://example.com/real-cover.png'
        for name, ref in [('cover.xhtml', '../Images/missing.jpg'),
                          ('frontcover.xhtml', 'https://res.weread.qq.com/wrepub/missing.jpg')]:
            with self.subTest(name=name):
                self.book.chapters = [('封面', ['Text/' + name])]
                def read(_, path):
                    if path.endswith('.xhtml'):
                        return ('<html><body><img src="' + ref + '"/></body></html>').encode()
                    raise FileNotFoundError(path)
                with patch.object(w, 'read', read), patch.object(w, 'urlopen', return_value=io.BytesIO(PNG)) as fetch:
                    path = w.export(self.book, self.output)
                fetch.assert_called_once_with(self.book.cover, timeout=15)
                with ZipFile(path) as z:
                    opf = ET.fromstring(z.read('EPUB/content.opf'))
                    self.assertEqual(len(opf.findall('.//{*}itemref')), 1)
                    self.assertIn(b'../_weread/cover.png', z.read('EPUB/Text/' + name))

    def test_invalid_cover_cannot_publish_a_successful_export(self):
        self.book.cover = 'https://example.com/bad.png'
        with patch.object(w, 'read', return_value=b'<html><body>Body</body></html>'), \
                patch.object(w, 'urlopen', return_value=io.BytesIO(b'<html>Error</html>')):
            with self.assertRaisesRegex(ValueError, '封面不是有效'):
                w.export(self.book, self.output)
        self.assertFalse(list(self.output.iterdir()))

    def test_missing_larger_cover_falls_back_to_catalogue_url(self):
        url = 'https://cdn.weread.qq.com/weread/cover/1/s_book.jpg'
        with patch.object(w, 'urlopen', side_effect=[HTTPError(url, 404, 'Not found', {}, None), io.BytesIO(PNG)]) as fetch:
            self.assertEqual(w.cover_image(url), (PNG, '.png'))
        self.assertEqual(fetch.call_args_list[0].args[0], url.replace('/s_', '/t6_'))
        self.assertEqual(fetch.call_args_list[1].args[0], url)

    def test_concurrent_same_title_exports_preserve_all_files(self):
        books = [w.Book(f'/data/12345678/books/{n}/0/', '同名书籍', '作者', self.book.chapters, '')
                 for n in range(3)]
        page = b'<html><body><p>Concurrent export</p></body></html>'
        with patch.object(w, 'read', return_value=page), ThreadPoolExecutor(max_workers=3) as pool:
            paths = list(pool.map(lambda book: w.export(book, self.output), books))
        self.assertEqual(len(set(paths)), 3)
        for path in paths:
            with ZipFile(path) as z:
                self.assertIsNone(z.testzip())
                self.assertIn(b'Concurrent export', z.read('EPUB/Text/1.html'))

    def test_asset_paths_stay_in_book(self):
        self.assertEqual(w.local_path('Text', '../Images/a.jpg'), 'Images/a.jpg')
        for ref in ('../../outside', '/outside', '%2e%2e/%2e%2e/outside', 'D:/x', '..\\x'):
            with self.assertRaises(ValueError):
                w.local_path('Text', ref)


class CryptoTest(unittest.TestCase):
    def test_decrypts_synthetic_segment_with_crc_check(self):
        self.assertEqual(decode_package(PACKAGE, '12345678'), {
            'Text/chapter.xhtml': b'<html><body>synthetic chapter</body></html>'})

    def test_rejects_wrong_account_truncation_and_corruption(self):
        with self.assertRaises((ValueError, RuntimeError)):
            decode_package(PACKAGE, '87654321')
        for blob in (PACKAGE[:10], PACKAGE[:-1], bytes(4) + PACKAGE[4:]):
            with self.assertRaises(ValueError):
                decode_package(blob, '12345678')
        damaged = bytearray(PACKAGE)
        damaged[125] ^= 1
        with self.assertRaises((ValueError, RuntimeError, BadZipFile)):
            decode_package(damaged, '12345678')

    def test_xhtml_normalization_preserves_text_and_checks_conflicts(self):
        dom, count = w.parse_xhtml(b'<html><body><p>A&nbsp;B</p><img data-w="1" data-w="1"/></body></html>')
        self.assertEqual(count, 1)
        self.assertEqual(''.join(dom.itertext()), 'A\xa0B')
        with self.assertRaises(ValueError):
            w.parse_xhtml(b'<html><img data-w="1" data-w="2"/></html>')

    def test_orphan_repair_does_not_change_comments_or_cdata(self):
        dom, count = w.parse_xhtml(b'<html><body>A</span><p><![CDATA[</span>&nbsp;]]></p><!-- </span> --><img data-w="1" data-w="1"/></body></html>')
        self.assertEqual(''.join(dom.itertext()), 'A</span>&nbsp;')
        self.assertEqual(count, 1)

    def test_bare_ampersands_preserve_text_and_attributes(self):
        dom, _ = w.parse_xhtml(b'<html><body><p>Eggs & Bread</p><a href="?a=1&b=2">Link</a><p><![CDATA[& raw]]></p></body></html>')
        self.assertEqual(''.join(dom.itertext()), 'Eggs & BreadLink& raw')
        self.assertEqual(dom.find('.//a').get('href'), '?a=1&b=2')
        with self.assertRaises(ET.ParseError):
            w.parse_xhtml(b'<html>&unknown;</html>')


if __name__ == '__main__':
    unittest.main()
