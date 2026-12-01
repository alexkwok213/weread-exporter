"""Android WeRead plaintext cache export (synthetic data only)."""
from contextlib import closing
from pathlib import Path
import json
import sqlite3
import tempfile
import unittest
import zipfile

import worker


class AndroidCacheTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / '123456'
        self.books = self.root / 'books'
        book = self.books / '7' / '0'
        book.mkdir(parents=True)
        (book / 'text00001.html').write_text(
            '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>第一章</title></head>'
            '<body><p>Android 明文正文</p></body></html>', encoding='utf-8')
        (book / 'flow0001.css').write_text('body {color:black}', encoding='utf-8')
        with closing(sqlite3.connect(self.root / 'WRReader')) as db:
            db.execute('create table Book(bookId TEXT,title TEXT,author TEXT,isbn TEXT,publisher TEXT,chapterSize INTEGER,format TEXT)')
            db.execute('create table Chapter(bookId TEXT,chapterIdx INTEGER,title TEXT,level INTEGER,files TEXT)')
            db.execute("insert into Book values('7','测试书','作者','','测试出版社',1,'epub')")
            db.execute("insert into Chapter values('7',1,'第一章',1,?)", (json.dumps(['text00001.html']),))
            db.commit()
        previous = (worker.MODE, worker.ANDROID_ROOT)
        worker.MODE = 'android'
        worker.ANDROID_ROOT = self.root
        self.addCleanup(lambda: setattr(worker, 'MODE', previous[0]))
        self.addCleanup(lambda: setattr(worker, 'ANDROID_ROOT', previous[1]))

    def test_discovers_plaintext_chapters(self):
        item = worker.discover()[0]
        self.assertTrue(item['ready'], item['status'])
        self.assertEqual(item['downloaded'], 1)
        self.assertEqual(item['expected'], 1)
        self.assertEqual(item['metadata']['chapters'][0]['paths'], ['0/text00001.html'])

    def test_exports_epub(self):
        output = Path(self.temp.name) / 'output'
        result = worker.export_one('123456:7', output, Path(self.temp.name) / 'state.json',
                                   Path(self.temp.name) / 'cache', Path(self.temp.name) / 'seed')
        self.assertTrue(result['ok'] if 'ok' in result else True)
        data = result['result'] if 'result' in result else result
        with zipfile.ZipFile(data['epub']) as archive:
            self.assertIsNone(archive.testzip())
            self.assertIn('Android 明文正文', archive.read('OEBPS/0/text00001.html').decode('utf-8'))
            self.assertIn('第一章', archive.read('OEBPS/nav.xhtml').decode('utf-8'))


if __name__ == '__main__':
    unittest.main()
