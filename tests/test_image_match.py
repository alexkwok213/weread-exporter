"""Geometry + unpack-order pairing for Android WeRead image files."""
from contextlib import closing
from pathlib import Path
import json
import os
import sqlite3
import tempfile
import unittest
import zipfile

import image_match
import worker

GIF = (b'GIF89a\x02\x00\x02\x00\x80\x00\x00\x00\x00\x00\xff\xff\xff!\xf9\x04'
       b'\x00\x00\x00\x00\x00,\x00\x00\x00\x00\x02\x00\x02\x00\x00\x02\x02D'
       b'\x01\x00;')


def gif_with(seed):
    """A structurally valid GIF whose payload differs per seed."""
    return GIF[:-3] + bytes([seed & 0xFF]) + b';'


class DimensionTest(unittest.TestCase):
    def test_gif(self):
        self.assertEqual(image_match.image_dimensions(gif_with(1)), (2, 2))

    def test_jpeg(self):
        blob = (b'\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00'
                b'\xff\xc0\x00\x11\x08\x00\x64\x00\xc8\x03\x01\x22\x00\x02\x11\x01\x03\x11\x01')
        self.assertEqual(image_match.image_dimensions(blob), (200, 100))

    def test_png(self):
        blob = (b'\x89PNG\r\n\x1a\n' + b'\x00\x00\x00\rIHDR' +
                (640).to_bytes(4, 'big') + (480).to_bytes(4, 'big') + b'\x08\x02\x00\x00\x00')
        self.assertEqual(image_match.image_dimensions(blob), (640, 480))

    def test_unknown(self):
        self.assertIsNone(image_match.image_dimensions(b'not an image'))


class HintTest(unittest.TestCase):
    def test_width_and_ratio(self):
        self.assertEqual(image_match.hint_geometry(
            {'data-w': '852px', 'data-ratio': '1.438', 'data-w-new': '1225px'}),
            (852, 1225))

    def test_ratio_only(self):
        self.assertEqual(image_match.hint_geometry(
            {'data-w': '600px', 'data-ratio': '1.333'}), (600, 800))

    def test_missing(self):
        self.assertIsNone(image_match.hint_geometry({'src': 'x.jpg'}))


class AssignTest(unittest.TestCase):
    def test_duplicate_geometry_uses_order(self):
        requests = [{'key': 'u1', 'size': (852, 1225)},
                    {'key': 'u2', 'size': (852, 1225)}]
        candidates = [{'key': 'a', 'size': (852, 1225)},
                      {'key': 'b', 'size': (852, 1225)}]
        self.assertEqual(image_match.assign_images(requests, candidates),
                         {'u1': 'a', 'u2': 'b'})

    def test_unique_geometry_wins_over_order(self):
        requests = [{'key': 'u1', 'size': (600, 800)},
                    {'key': 'u2', 'size': (622, 533)}]
        candidates = [{'key': 'a', 'size': (622, 533)},
                      {'key': 'b', 'size': (600, 800)}]
        self.assertEqual(image_match.assign_images(requests, candidates),
                         {'u1': 'b', 'u2': 'a'})

    def test_missing_hint_falls_back_to_order(self):
        requests = [{'key': 'u1', 'size': None}, {'key': 'u2', 'size': (10, 10)}]
        candidates = [{'key': 'a', 'size': (10, 10)}, {'key': 'b', 'size': (99, 99)}]
        mapping = image_match.assign_images(requests, candidates)
        self.assertEqual(mapping['u2'], 'a')
        self.assertEqual(mapping['u1'], 'b')


class AndroidImageExportTest(unittest.TestCase):
    """Two chapters whose images share the same geometry must not swap."""

    CHAPTER = ('<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{title}</title></head>'
               '<body><p>{title}</p><img alt="p" src="{url}" data-w="2px" data-ratio="1.0"'
               ' data-w-new="2px"/></body></html>')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name) / '123456'
        self.book = self.root / 'books' / '7'
        text = self.book / '0'
        text.mkdir(parents=True)
        self.urls = ['https://res.weread.qq.com/wrepub/CB_KEY_Image%05d.jpg' % i
                     for i in (1, 2)]
        (text / 'text00001.html').write_text(
            self.CHAPTER.format(title='第一章', url=self.urls[0]), encoding='utf-8')
        (text / 'text00002.html').write_text(
            self.CHAPTER.format(title='第二章', url=self.urls[1]), encoding='utf-8')
        self.files = {}
        for index, name in enumerate(('a' * 64, 'b' * 64)):
            path = self.book / name
            path.write_bytes(gif_with(index + 1))
            self.files[name] = path.read_bytes()
            # The chapter package that was unpacked first wins the tie.
            stamp = 1_700_000_000_000_000_000 + index * 10 ** 9
            os.utime(path, ns=(stamp, stamp))
        with closing(sqlite3.connect(self.root / 'WRReader')) as db:
            db.execute('create table Book(bookId TEXT,title TEXT,author TEXT,isbn TEXT,'
                       'publisher TEXT,chapterSize INTEGER,format TEXT)')
            db.execute('create table Chapter(bookId TEXT,chapterIdx INTEGER,title TEXT,'
                       'level INTEGER,files TEXT)')
            db.execute("insert into Book values('7','图文测试','作者','','出版社',2,'epub')")
            db.execute('insert into Chapter values(?,?,?,?,?)',
                       ('7', 1, '第一章', 1, json.dumps(['text00001.html'])))
            db.execute('insert into Chapter values(?,?,?,?,?)',
                       ('7', 2, '第二章', 1, json.dumps(['text00002.html'])))
            db.commit()
        previous = (worker.MODE, worker.ANDROID_ROOT)
        worker.MODE = 'android'
        worker.ANDROID_ROOT = self.root
        self.addCleanup(lambda: setattr(worker, 'MODE', previous[0]))
        self.addCleanup(lambda: setattr(worker, 'ANDROID_ROOT', previous[1]))

    def test_images_follow_reading_order(self):
        output = Path(self.temp.name) / 'output'
        result = worker.export_one('123456:7', output,
                                   Path(self.temp.name) / 'state.json',
                                   Path(self.temp.name) / 'cache',
                                   Path(self.temp.name) / 'seed')
        data = result['result'] if 'result' in result else result
        import posixpath
        import xml.etree.ElementTree as ET
        with zipfile.ZipFile(data['epub']) as archive:
            self.assertIsNone(archive.testzip())
            names = set(archive.namelist())
            order = []
            for chapter in ('OEBPS/0/text00001.html', 'OEBPS/0/text00002.html'):
                root = ET.fromstring(archive.read(chapter))
                src = [n.get('src') for n in root.iter()
                       if n.tag.rsplit('}', 1)[-1] == 'img'][0]
                target = posixpath.normpath(
                    posixpath.join(posixpath.dirname(chapter), src))
                self.assertIn(target, names)
                order.append(archive.read(target))
        self.assertEqual(order, [self.files['a' * 64], self.files['b' * 64]])


if __name__ == '__main__':
    unittest.main()
