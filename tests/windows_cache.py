"""Discover installed WeRead sources without modifying the Windows registry."""
from contextlib import nullcontext
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
import win_cache as cache
import win_library as library


class CacheDiscoveryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()

    def image(self, relative):
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'test fixture')
        return path

    def test_reads_both_registry_views_and_uses_the_registered_data_location(self):
        disk = self.image('Custom Data/data.vhd')
        root64 = (cache.winreg.HKEY_LOCAL_MACHINE, cache.ANDROWS_KEY, cache.winreg.KEY_WOW64_64KEY)
        root32 = (cache.winreg.HKEY_CURRENT_USER, cache.UNINSTALL_KEY + r'\com.tencent.weread',
                  cache.winreg.KEY_WOW64_32KEY)
        installed_under = self.folder / 'Custom Engine'
        records = {
            root64: {'AndrowsData': str(disk.parent)},
            root32: {'UninstallString': f'"{installed_under / "Application" / "Uninstall.exe"}" --uninstall-app package'},
        }

        def open_key(hive, key, _reserved, flags):
            match = hive, key, flags & (cache.winreg.KEY_WOW64_64KEY | cache.winreg.KEY_WOW64_32KEY)
            if match not in records:
                raise FileNotFoundError(key)
            return nullcontext(records[match])

        def query_value(record, name):
            if name not in record:
                raise FileNotFoundError(name)
            return record[name], cache.winreg.REG_SZ

        with patch.object(cache.winreg, 'OpenKey', side_effect=open_key), \
                patch.object(cache.winreg, 'QueryValueEx', side_effect=query_value), \
                patch.object(library, 'default_installations', return_value=()), \
                patch.object(library, 'library', return_value=nullcontext(None)) as open_cache, \
                patch.object(library, 'entries', return_value=[]) as validate:
            installed, roots = cache.registered_installations()
            self.assertTrue(installed)
            self.assertEqual(roots, [disk.parent, installed_under])
            self.assertEqual(library.find_disk(), disk)
        open_cache.assert_called_once_with(disk)
        validate.assert_called_once_with(None, library.DATABASES)

    def test_unrelated_registered_disk_does_not_prevent_finding_the_default(self):
        stale = self.image('Old Androws/Image/data.vhd')
        default = self.image('Tencent/Androws/Image/data.vhd')
        with patch.object(library, 'registered_installations', return_value=(True, [stale.parent.parent])), \
                patch.object(library, 'default_installations', return_value=[default.parent.parent]), \
                patch.object(library, 'library', side_effect=lambda path: nullcontext(path)), \
                patch.object(library, 'entries', side_effect=[FileNotFoundError(), []]) as validate:
            self.assertEqual(library.find_disk(), default)
        self.assertEqual([call.args[0] for call in validate.call_args_list], [stale, default])

    def test_manual_file_takes_precedence_and_invalid_file_is_rejected(self):
        disk = self.image('Moved Cache/book-cache.vhd')
        with patch.object(library, 'registered_installations') as lookup, \
                patch.object(library, 'library', return_value=nullcontext(None)), \
                patch.object(library, 'entries', return_value=[]):
            self.assertEqual(library.find_disk(disk), disk)
        lookup.assert_not_called()
        with self.assertRaisesRegex(library.CacheNotFound, '所选文件里没有可读取'):
            library.find_disk(disk)

    def test_empty_image_does_not_hide_an_image_with_a_local_library(self):
        empty = self.image('Empty/Image/data.vhd')
        current = self.image('Current/Image/data.vhd')

        def listing(volume, path):
            if volume == empty:
                return []
            return ['12345678'] if path == library.DATABASES else ['books', 'WRReader']

        with patch.object(library, 'registered_installations', return_value=(True, [empty.parent.parent])), \
                patch.object(library, 'default_installations', return_value=[current.parent.parent]), \
                patch.object(library, 'library', side_effect=lambda path: nullcontext(path)), \
                patch.object(library, 'entries', side_effect=listing):
            self.assertEqual(library.find_disk(), current)

    def test_no_cache_reports_the_installed_we_read_record(self):
        with patch.object(library, 'registered_installations', return_value=(True, [])), \
                patch.object(library, 'default_installations', return_value=()):
            with self.assertRaisesRegex(library.CacheNotFound, '已检测到微信读书的安装记录'):
                library.find_disk()
