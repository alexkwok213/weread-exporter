"""Read coherent catalogue copies while the Android client updates its WAL."""
from contextlib import nullcontext
from pathlib import Path
import hashlib
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import win_library as w


class CatalogueSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        path = Path(self.temp.name) / 'source.db'
        db = sqlite3.connect(path)
        db.executescript('CREATE TABLE Book(id INTEGER); INSERT INTO Book VALUES(7); '
                         'CREATE TABLE Chapter(id INTEGER); CREATE TABLE ShelfItem(id INTEGER);')
        db.close()
        self.data = path.read_bytes()
        self.source = path
        for name, value in [('library', nullcontext(None)), ('entries', ['WRReader'])]:
            item = patch.object(w, name, return_value=value)
            item.start()
            self.addCleanup(item.stop)

    def test_retries_an_incomplete_snapshot_without_modifying_source(self):
        with patch.object(w, 'read', side_effect=[b'incomplete', self.data]) as read, \
                patch.object(w.time, 'sleep') as wait:
            with w.catalogue_snapshot('/account') as db:
                self.assertEqual(db.execute('SELECT id FROM Book').fetchone()[0], 7)
        self.assertEqual(read.call_count, 2)
        wait.assert_called_once()
        self.assertEqual(self.source.read_bytes(), self.data)

    def test_falls_back_to_a_valid_checkpoint_when_wal_recovery_fails(self):
        connect = sqlite3.connect
        broken = Mock()
        broken.execute.side_effect = sqlite3.DatabaseError('stale WAL')
        def open_copy(path, *args, **kwargs):
            return connect(path, *args, **kwargs) if kwargs.get('uri') else broken
        with patch.object(w, 'read', return_value=self.data), patch.object(w.sqlite3, 'connect', side_effect=open_copy):
            with w.catalogue_snapshot('/account') as db:
                self.assertEqual(db.execute('SELECT id FROM Book').fetchone()[0], 7)
        broken.close.assert_called_once()

    def test_does_not_require_the_clients_unrelated_fts_tokenizer(self):
        db = sqlite3.connect(self.source)
        db.execute("CREATE VIRTUAL TABLE Search USING fts5(text, tokenize='unicode61')")
        db.execute('PRAGMA writable_schema=ON')
        db.execute("UPDATE sqlite_master SET sql=replace(sql,'unicode61','tag') WHERE name='Search'")
        db.commit()
        db.close()
        with patch.object(w, 'read', return_value=self.source.read_bytes()):
            with w.catalogue_snapshot('/account') as snapshot:
                self.assertEqual(snapshot.execute('SELECT id FROM Book').fetchone()[0], 7)

    def test_consumer_errors_are_not_misreported_as_snapshot_races(self):
        with patch.object(w, 'read', return_value=self.data) as read:
            with self.assertRaisesRegex(sqlite3.DatabaseError, 'consumer error'):
                with w.catalogue_snapshot('/account'):
                    raise sqlite3.DatabaseError('consumer error')
        read.assert_called_once()


class CatalogueIsolationTest(unittest.TestCase):
    def test_a_bad_chapter_index_does_not_hide_the_next_book(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript('CREATE TABLE Book(bookId TEXT,title TEXT,author TEXT,chapterSize INTEGER,lastChapterIdx INTEGER,format TEXT,offlineStatus INTEGER,cover TEXT); '
                         'CREATE TABLE Chapter(bookId TEXT,title TEXT,files TEXT,chapterUid INTEGER,chapterIdx INTEGER); '
                         "INSERT INTO Book VALUES('bad','损坏索引','作者',1,1,'epub',2,''); "
                         "INSERT INTO Book VALUES('good','完整书籍','作者',1,1,'epub',2,''); "
                         "INSERT INTO Chapter VALUES('bad','章节','invalid json',1,1); "
                         "INSERT INTO Chapter VALUES('good','章节','[\"Text/1.xhtml\"]',1,1);")
        source = Mock()
        source.digest = hashlib.sha256()
        source.decoded = {}
        source.get.return_value = b'<html><body>test</body></html>'
        with patch.object(w, 'entries', return_value=['bad', 'good']), \
                patch.object(w, 'BookFiles', return_value=source):
            books = list(w.catalogue(None, '/data/12345678', db))
        self.assertEqual(len(books), 2)
        self.assertIn('缓存读取失败', books[0].issue)
        self.assertTrue(books[1].ready)
        self.assertEqual(books[1].downloaded, 1)


class CatalogueCacheTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(':memory:')
        self.addCleanup(self.db.close)
        self.db.executescript('CREATE TABLE Chapter(bookId TEXT,title TEXT,files TEXT,chapterUid INTEGER,chapterIdx INTEGER); '
                              "INSERT INTO Chapter VALUES('1','章节','[\"Text/1.xhtml\"]',1,1);")
        self.row = ('书名', '作者', 1, 'epub', 2, '')
        item = patch.dict(w._catalogue_cache, clear=True)
        item.start()
        self.addCleanup(item.stop)

    def inspect(self, row=None):
        return w.inspect_book(None, '/data/12345678/books', '1', row or self.row, self.db)

    def test_unchanged_verified_archives_skip_repeated_decryption(self):
        with patch.object(w, 'archives', return_value=[('segment.res', b'archive')]) as archives, \
                patch.object(w, 'decode_package', return_value={'Text/1.xhtml': b'body'}) as decode:
            first = self.inspect()
            first.exported, first.epub = True, 'saved.epub'
            again = self.inspect()
            self.assertEqual(again.fingerprint, first.fingerprint)
            self.assertFalse(again.exported)
            self.assertEqual(again.epub, '')
            self.assertEqual(decode.call_count, 1)
            self.assertEqual(archives.call_count, 2)
            archives.return_value = [('segment.res', b'updated archive')]
            decode.return_value = {'Text/1.xhtml': b'updated body'}
            updated = self.inspect()
            self.assertNotEqual(updated.fingerprint, first.fingerprint)
            self.assertEqual(decode.call_count, 2)

    def test_catalogue_changes_invalidate_verified_archive_cache(self):
        with patch.object(w, 'archives', return_value=[('segment.res', b'archive')]), \
                patch.object(w, 'decode_package', return_value={'Text/1.xhtml': b'body'}):
            first = self.inspect()
            changed = self.inspect(('新书名',) + self.row[1:])
        self.assertEqual(changed.title, '新书名')
        self.assertNotEqual(changed.fingerprint, first.fingerprint)

    def test_unpacked_chapters_are_checked_on_every_scan(self):
        with patch.object(w, 'archives', return_value=[]), \
                patch.object(w, 'read', side_effect=[b'first', b'changed']):
            first, changed = self.inspect(), self.inspect()
        self.assertNotEqual(first.fingerprint, changed.fingerprint)
        self.assertEqual(len(w._catalogue_cache), 0)

    def test_verified_archive_fingerprint_survives_a_restart(self):
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(w, 'library', return_value=nullcontext(None)), \
                patch.object(w, 'entries', side_effect=lambda _, path: {
                    w.DATABASES: ['12345678'],
                    w.DATABASES + '/12345678': ['books'],
                }[path]), \
                patch.object(w, 'catalogue_snapshot', return_value=nullcontext(self.db)), \
                patch.object(w, 'catalogue', side_effect=lambda *_: [self.inspect()]), \
                patch.object(w, 'archives', return_value=[('segment.res', b'archive')]), \
                patch.object(w, 'decode_package', return_value={'Text/1.xhtml': b'body'}) as decode:
            cache = Path(tmp) / 'scan_cache.json'
            first = w.scan(cache_file=cache)
            w._catalogue_cache.clear()
            second = w.scan(cache_file=cache)
            self.assertEqual(second, first)
            decode.assert_called_once()
