"""Run the Mac CLI against a synthetic WeRead container and real export files."""
import base64
import fcntl
import hashlib
import os
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from xml.etree import ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[1]
XHTML = '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Test</title></head><body>{}</body></html>'
PIXEL = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')


class MacCLITest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = self.root / 'Data'
        self.output = self.root / 'out'
        self.state = self.root / 'state.json'
        (self.data / 'Documents').mkdir(parents=True)
        # An unrelated broken account must not be opened during a targeted scan.
        (self.data / 'Library/456/Books/9').mkdir(parents=True)
        db = sqlite3.connect(self.data / 'Documents/WeReadDB_123.db')
        try:
            db.execute('create table WRBook(bookId TEXT,title TEXT,author TEXT,isbn TEXT,publisher TEXT,chapterSize INTEGER,format TEXT)')
            db.execute('create table WRChapter(bookId TEXT,chapterIdx INTEGER,title TEXT,indentLevel INTEGER,relativePath TEXT,relativePaths BLOB)')
            for book_id, title in [('1', '测试一'), ('2', '测试二')]:
                book = self.data / 'Library/123/Books' / book_id
                (book / 'Text').mkdir(parents=True)
                (book / 'Images').mkdir()
                (book / 'Text/FrontCover.xhtml').write_text(
                    XHTML.format('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink">'
                                 '<image xlink:href="../Images/cover.png" width="1" height="1"/></svg>'), encoding='utf-8')
                (book / 'Text/ch.xhtml').write_text(XHTML.format('<p>正文</p><img src="../Images/cover.png"/>'), encoding='utf-8')
                (book / 'Images/cover.png').write_bytes(PIXEL)
                db.execute("insert into WRBook values(?,?,'示例作者','','',2,'epub')", (book_id, title))
                db.execute("insert into WRChapter values(?,1,'封面',1,'Text/FrontCover.xhtml',NULL)", (book_id,))
                db.execute("insert into WRChapter values(?,2,'章节',1,'Text/ch.xhtml',NULL)", (book_id,))
            url = 'https://cdn.weread.qq.com/test-cover'
            db.execute('alter table WRBook add column coverUrl TEXT')
            db.execute("update WRBook set coverUrl=? where bookId='2'", (url,))
            seeded = self.root / 'images/2' / hashlib.md5(url.encode()).hexdigest()
            seeded.parent.mkdir(parents=True)
            seeded.write_bytes(PIXEL)
            db.commit()
        finally:
            db.close()

    def cli(self, *args, code=0):
        bundled = os.environ.get('WEREAD_TEST_CLI')
        command = [bundled] if bundled else [sys.executable, '-B', str(ROOT / 'src/mac_cli.py')]
        process = subprocess.run([*command, *args,
                                  '--data', str(self.data), '--output', str(self.output),
                                  '--state', str(self.state)], capture_output=True, text=True)
        self.assertEqual(process.returncode, code, process.stdout + process.stderr)
        result = json.loads(process.stdout)
        self.assertEqual(result['schema_version'], 1)
        return result

    def test_targeted_scan_and_all_formats_share_desktop_history(self):
        args = ('--id', '123:1', '--id', '123:2', '--jobs', '2')
        scan = self.cli('scan', '--id', '123:1', '--query', '测试一 示例作者')
        self.assertEqual([(b['id'], b['status']) for b in scan['books']], [('123:1', 'ready')])
        self.assertGreater(scan['books'][0]['cached_at'], 0)
        for format in ('epub', 'markdown', 'txt'):
            result = self.cli('export', *args, '--format', format)
            self.assertEqual(result['counts']['exported'], 2)
            path = Path(result['results'][0]['path'])
            if format == 'epub':
                with zipfile.ZipFile(path) as archive:
                    self.assertIsNone(archive.testzip())
                    opf = ET.fromstring(archive.read('OEBPS/content.opf'))
                    cover = [n.get('href') for n in opf.iter() if n.get('properties') == 'cover-image']
                    self.assertEqual(cover, ['Images/cover.png'])
                second = Path(result['results'][1]['path'])
                with zipfile.ZipFile(second) as archive:
                    opf = ET.fromstring(archive.read('OEBPS/content.opf'))
                    cover = [n.get('href') for n in opf.iter() if n.get('properties') == 'cover-image']
                    self.assertEqual(cover, ['weread_exporter/cover.png'])
                    self.assertEqual(archive.read('OEBPS/' + cover[0]), PIXEL)
            else:
                self.assertIn('正文', path.read_text('utf-8'))
                if format == 'markdown':
                    self.assertEqual((path.parent / 'images/0001.png').read_bytes(), PIXEL)
            self.assertEqual(self.cli('export', *args, '--format', format)['counts']['skipped'], 2)
        self.data.rename(self.root / 'offline')
        history = self.cli('status', '--format', 'markdown')
        self.assertEqual(history['count'], 2)
        self.assertIsNone(history['books'][0]['source_cached'])
        self.assertEqual(len(json.loads(self.state.read_text())), 6)

    @unittest.skipUnless(Path('/Applications/Google Chrome.app').is_dir() or
                         (Path.home() / 'Applications/Google Chrome.app').is_dir(),
                         'Google Chrome is required for PDF export')
    def test_pdf_export_embeds_images_and_preserves_epub_history(self):
        args = ('--id', '123:1')
        epub = Path(self.cli('export', *args)['results'][0]['path'])
        original = epub.read_bytes()
        result = self.cli('export', *args, '--format', 'pdf')
        pdf = Path(result['results'][0]['path'])
        self.assertEqual(pdf.suffix, '.pdf')
        self.assertEqual(epub.read_bytes(), original)
        self.assertRegex(pdf.read_bytes(), rb'/Subtype\s*/Image\b')
        check = self.root / 'check.swift'
        check.write_text(
            'import PDFKit\n'
            'let url = URL(fileURLWithPath: CommandLine.arguments[1])\n'
            'let book = PDFDocument(url: url)\n'
            'print(book?.string ?? "")\n', encoding='utf-8')
        text = subprocess.check_output(['xcrun', 'swift', str(check), str(pdf)], text=True)
        self.assertIn('正文', text)
        self.assertEqual(self.cli('export', *args, '--format', 'pdf')['counts']['skipped'], 1)
        self.assertEqual(self.cli('status', '--format', 'pdf')['count'], 1)
        self.assertEqual(self.cli('status', '--format', 'epub')['count'], 1)

    def test_scan_uses_local_shelf_group_assignments(self):
        path = self.data / 'Documents/WeReadDB_123.db'
        with sqlite3.connect(path) as db:
            db.execute('alter table WRBook add column archive TEXT')
            db.execute('create table WRArchive(archiveId TEXT,name TEXT,bookIds BLOB)')
            db.execute("insert into WRArchive values('shelf-1','待阅',NULL)")
            db.execute("update WRBook set archive='shelf-1' where bookId='1'")
            db.execute("update WRBook set archive='deleted' where bookId='2'")
        result = self.cli('scan', '--id', '123:1', '--id', '123:2')
        by_id = {book['id']: book for book in result['books']}
        self.assertEqual(by_id['123:1'].get('shelf_group'), {'id': '123:shelf-1', 'name': '待阅'})
        self.assertIsNone(by_id['123:2'].get('shelf_group'))

    def test_batch_reports_missing_id_without_losing_success(self):
        result = self.cli('export', '--id', '123:1', '--id', '123:99', '--format', 'txt', code=1)
        self.assertEqual(result['counts']['exported'], 1)
        self.assertEqual(result['counts']['not_found'], 1)
        self.assertEqual(self.cli('status', '--format', 'txt')['count'], 1)

    def test_bulk_export_ignores_incomplete_books(self):
        (self.data / 'Library/456/Books/9').rmdir()
        (self.data / 'Library/123/Books/2/Text/ch.xhtml').unlink()
        result = self.cli('export', '--all', '--format', 'txt')
        self.assertEqual(result['counts']['exported'], 1)
        self.assertEqual(result['counts']['not_ready'], 0)

    def test_reads_work_while_desktop_writes(self):
        lock = self.root / 'state.json.writer.lock'
        with lock.open('a') as handle:
            fcntl.flock(handle, fcntl.LOCK_SH)
            self.assertTrue(self.cli('status')['busy'])
            self.assertEqual(self.cli('scan', '--id', '123:1')['count'], 1)
            self.assertEqual(self.cli('export', '--id', '123:1', code=3)['kind'], 'busy')
        self.assertFalse(self.cli('status')['busy'])

    def test_command_requires_explicit_selection(self):
        result = self.cli('export', code=2)
        self.assertEqual(result['kind'], 'usage')


if __name__ == '__main__':
    unittest.main()
