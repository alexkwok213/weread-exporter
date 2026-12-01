"""Cross-platform building blocks used by the Windows port."""
import binascii
import tempfile
import threading
import time
from pathlib import Path
import unittest

import platform_compat
import worker


class CompatTest(unittest.TestCase):
    def test_aes_cbc_matches_nist_vector(self):
        key = binascii.unhexlify('2b7e151628aed2a6abf7158809cf4f3c')
        iv = binascii.unhexlify('000102030405060708090a0b0c0d0e0f')
        cipher = binascii.unhexlify(
            '7649abac8119b246cee98e9b12e9197d5086cb9b507219ee95db113a917678b2')
        expected = binascii.unhexlify(
            '6bc1bee22e409f96e93d7e117393172aae2d8a571e03ac9c9eb76fac45af8e51')
        self.assertEqual(platform_compat._aes_cbc_python(cipher, key, iv, unpad=False), expected)

    def test_invalid_pkcs7_padding_is_rejected(self):
        key = binascii.unhexlify('2b7e151628aed2a6abf7158809cf4f3c')
        iv = binascii.unhexlify('000102030405060708090a0b0c0d0e0f')
        cipher = binascii.unhexlify('7649abac8119b246cee98e9b12e9197d')
        with self.assertRaises(ValueError):
            platform_compat._aes_cbc_python(cipher, key, iv)

    def test_file_lock_is_exclusive_across_threads(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / 'test.lock'
            acquired = threading.Event()
            released = threading.Event()

            def holder():
                with platform_compat.file_lock(lock_path):
                    acquired.set()
                    released.wait(5)

            thread = threading.Thread(target=holder)
            thread.start()
            self.assertTrue(acquired.wait(5))
            start = time.monotonic()
            with platform_compat.file_lock(lock_path, timeout=5):
                waited = time.monotonic() - start
            released.set()
            thread.join()
            self.assertGreater(waited, 0)

    def test_android_probe_is_diagnostic_only(self):
        result = worker.android_probe()
        self.assertIn('installed', result)
        self.assertIn('supported', result)


if __name__ == '__main__':
    unittest.main()
