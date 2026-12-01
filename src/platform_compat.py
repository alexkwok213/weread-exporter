"""Cross-platform file locking and AES-CBC decryption for weread-exporter.

The original project used fcntl and Apple CommonCrypto directly. This module
keeps the macOS behaviour, adds Windows BCrypt (fast path) and a dependency-free
pure Python AES fallback. Source caches are only ever read.
"""
import os
from pathlib import Path
import struct
import sys
import time

IS_WINDOWS = os.name == 'nt'


def default_support_dir():
    """Writable state/cache directory for the current platform."""
    if IS_WINDOWS:
        base = os.environ.get('LOCALAPPDATA') or str(Path.home() / 'AppData/Local')
        return os.path.join(base, 'WeReadExporter')
    return os.path.join(str(Path.home()), 'Library/Application Support/WeReadExporter')


class FileLock:
    """A tiny exclusive advisory lock suitable for cross-process JSON state writes."""

    def __init__(self, path, timeout=30, poll=0.1):
        self.path = Path(path)
        self.timeout = timeout
        self.poll = poll
        self.handle = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = self.path.open('a+b')
        if IS_WINDOWS:
            import msvcrt
            self.handle.seek(0)
            deadline = time.monotonic() + self.timeout
            while True:
                try:
                    msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
                    return self
                except OSError:
                    if time.monotonic() >= deadline:
                        self.handle.close()
                        raise TimeoutError('等待导出任务锁超时：' + str(self.path))
                    time.sleep(self.poll)
        else:
            import fcntl
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.handle is None:
            return False
        try:
            if IS_WINDOWS:
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
        finally:
            self.handle.close()
            self.handle = None
        return False


def file_lock(path, timeout=30):
    return FileLock(path, timeout=timeout)


# ---------------------------------------------------------------------------
# Dependency-free AES implementation (fallback when BCrypt/CommonCrypto are not
# available). ECB is internal; CBC and PKCS#7 padding are handled by aes_cbc.
# ---------------------------------------------------------------------------

_SBOX = [
    0x63,0x7c,0x77,0x7b,0xf2,0x6b,0x6f,0xc5,0x30,0x01,0x67,0x2b,0xfe,0xd7,0xab,0x76,
    0xca,0x82,0xc9,0x7d,0xfa,0x59,0x47,0xf0,0xad,0xd4,0xa2,0xaf,0x9c,0xa4,0x72,0xc0,
    0xb7,0xfd,0x93,0x26,0x36,0x3f,0xf7,0xcc,0x34,0xa5,0xe5,0xf1,0x71,0xd8,0x31,0x15,
    0x04,0xc7,0x23,0xc3,0x18,0x96,0x05,0x9a,0x07,0x12,0x80,0xe2,0xeb,0x27,0xb2,0x75,
    0x09,0x83,0x2c,0x1a,0x1b,0x6e,0x5a,0xa0,0x52,0x3b,0xd6,0xb3,0x29,0xe3,0x2f,0x84,
    0x53,0xd1,0x00,0xed,0x20,0xfc,0xb1,0x5b,0x6a,0xcb,0xbe,0x39,0x4a,0x4c,0x58,0xcf,
    0xd0,0xef,0xaa,0xfb,0x43,0x4d,0x33,0x85,0x45,0xf9,0x02,0x7f,0x50,0x3c,0x9f,0xa8,
    0x51,0xa3,0x40,0x8f,0x92,0x9d,0x38,0xf5,0xbc,0xb6,0xda,0x21,0x10,0xff,0xf3,0xd2,
    0xcd,0x0c,0x13,0xec,0x5f,0x97,0x44,0x17,0xc4,0xa7,0x7e,0x3d,0x64,0x5d,0x19,0x73,
    0x60,0x81,0x4f,0xdc,0x22,0x2a,0x90,0x88,0x46,0xee,0xb8,0x14,0xde,0x5e,0x0b,0xdb,
    0xe0,0x32,0x3a,0x0a,0x49,0x06,0x24,0x5c,0xc2,0xd3,0xac,0x62,0x91,0x95,0xe4,0x79,
    0xe7,0xc8,0x37,0x6d,0x8d,0xd5,0x4e,0xa9,0x6c,0x56,0xf4,0xea,0x65,0x7a,0xae,0x08,
    0xba,0x78,0x25,0x2e,0x1c,0xa6,0xb4,0xc6,0xe8,0xdd,0x74,0x1f,0x4b,0xbd,0x8b,0x8a,
    0x70,0x3e,0xb5,0x66,0x48,0x03,0xf6,0x0e,0x61,0x35,0x57,0xb9,0x86,0xc1,0x1d,0x9e,
    0xe1,0xf8,0x98,0x11,0x69,0xd9,0x8e,0x94,0x9b,0x1e,0x87,0xe9,0xce,0x55,0x28,0xdf,
    0x8c,0xa1,0x89,0x0d,0xbf,0xe6,0x42,0x68,0x41,0x99,0x2d,0x0f,0xb0,0x54,0xbb,0x16,
]
_INV_SBOX = [0] * 256
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i

_RCON = [0x01,0x02,0x04,0x08,0x10,0x20,0x40,0x80,0x1b,0x36,0x6c,0xd8,0xab,0x4d]


def _gmul(a, b):
    result = 0
    for _ in range(8):
        if b & 1:
            result ^= a
        high = a & 0x80
        a = (a << 1) & 0xff
        if high:
            a ^= 0x1b
        b >>= 1
    return result


def _expand_key(key):
    if len(key) not in (16, 24, 32):
        raise ValueError('Invalid AES key length')
    nk = len(key) // 4
    nr = nk + 6
    words = [list(key[i:i + 4]) for i in range(0, len(key), 4)]
    for index in range(nk, 4 * (nr + 1)):
        temp = list(words[index - 1])
        if index % nk == 0:
            temp = temp[1:] + temp[:1]
            temp = [_SBOX[b] for b in temp]
            temp[0] ^= _RCON[index // nk - 1]
        elif nk > 6 and index % nk == 4:
            temp = [_SBOX[b] for b in temp]
        words.append([words[index - nk][j] ^ temp[j] for j in range(4)])
    return [sum(words[round * 4:(round + 1) * 4], []) for round in range(nr + 1)]


def _decrypt_block(block, round_keys):
    state = [block[i] ^ round_keys[-1][i] for i in range(16)]
    for rnd in range(len(round_keys) - 2, 0, -1):
        # InvShiftRows: row r moves right by r.
        shifted = [0] * 16
        for row in range(4):
            for col in range(4):
                shifted[row + 4 * col] = state[row + 4 * ((col - row) % 4)]
        state = [_INV_SBOX[b] for b in shifted]
        state = [state[i] ^ round_keys[rnd][i] for i in range(16)]
        for col in range(4):
            a = state[4 * col:4 * col + 4]
            state[4 * col:4 * col + 4] = [
                _gmul(a[0], 14) ^ _gmul(a[1], 11) ^ _gmul(a[2], 13) ^ _gmul(a[3], 9),
                _gmul(a[0], 9) ^ _gmul(a[1], 14) ^ _gmul(a[2], 11) ^ _gmul(a[3], 13),
                _gmul(a[0], 13) ^ _gmul(a[1], 9) ^ _gmul(a[2], 14) ^ _gmul(a[3], 11),
                _gmul(a[0], 11) ^ _gmul(a[1], 13) ^ _gmul(a[2], 9) ^ _gmul(a[3], 14),
            ]
    shifted = [0] * 16
    for row in range(4):
        for col in range(4):
            shifted[row + 4 * col] = state[row + 4 * ((col - row) % 4)]
    state = [_INV_SBOX[b] for b in shifted]
    return bytes(state[i] ^ round_keys[0][i] for i in range(16))


def _aes_cbc_python(cipher, key, iv, unpad=True):
    round_keys = _expand_key(key)
    previous = iv
    plain = bytearray()
    for offset in range(0, len(cipher), 16):
        block = cipher[offset:offset + 16]
        if len(block) != 16:
            raise ValueError('Invalid AES input lengths')
        decrypted = _decrypt_block(block, round_keys)
        plain.extend(bytes(a ^ b for a, b in zip(decrypted, previous)))
        previous = block
    if not plain or not unpad:
        return bytes(plain)
    padding = plain[-1]
    if not 1 <= padding <= 16 or plain[-padding:] != bytes([padding]) * padding:
        raise ValueError('AES decryption failed; account/cache may not match')
    return bytes(plain[:-padding])


# ---------------------------------------------------------------------------
# Native fast paths.
# ---------------------------------------------------------------------------

_win_bcrypt = None
_mac_crypto = None


def _windows_aes(cipher, key, iv):
    global _win_bcrypt
    if _win_bcrypt is None:
        import ctypes
        from ctypes import wintypes
        bcrypt = ctypes.WinDLL('bcrypt', use_last_error=True)
        handle = ctypes.c_void_p()
        ok = bcrypt.BCryptOpenAlgorithmProvider(
            ctypes.byref(handle), 'AES', None, 0)
        if ok != 0:
            raise OSError('BCryptOpenAlgorithmProvider failed: ' + str(ok))
        mode = 'ChainingModeCBC'.encode('utf-16-le')
        ok = bcrypt.BCryptSetProperty(handle, 'ChainingMode', mode, len(mode), 0)
        if ok != 0:
            bcrypt.BCryptCloseAlgorithmProvider(handle, 0)
            raise OSError('BCryptSetProperty failed: ' + str(ok))
        bcrypt.BCryptOpenAlgorithmProvider.argtypes = [
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_wchar_p, ctypes.c_wchar_p, wintypes.DWORD]
        bcrypt.BCryptSetProperty.argtypes = [
            ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
        bcrypt.BCryptImportKey.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p,
            ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, wintypes.DWORD,
            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD]
        bcrypt.BCryptDecrypt.argtypes = [
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p,
            ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
        bcrypt.BCryptDestroyKey.argtypes = [ctypes.c_void_p]
        bcrypt.BCryptCloseAlgorithmProvider.argtypes = [ctypes.c_void_p, wintypes.DWORD]
        _win_bcrypt = (bcrypt, handle)
    bcrypt, algorithm = _win_bcrypt
    import ctypes
    blob = struct.pack('<III', 0x4d42444b, 1, 0) + key
    key_blob = ctypes.create_string_buffer(blob)
    key_handle = ctypes.c_void_p()
    status = bcrypt.BCryptImportKey(algorithm, None, 'KeyDataBlob',
        ctypes.byref(key_handle), None, 0, key_blob, len(blob), 0)
    if status != 0:
        raise ValueError('AES decryption failed; account/cache may not match')
    try:
        source = ctypes.create_string_buffer(cipher)
        ivbuf = ctypes.create_string_buffer(iv)
        target = ctypes.create_string_buffer(len(cipher) + 16)
        written = ctypes.c_uint32()
        status = bcrypt.BCryptDecrypt(key_handle, source, len(cipher), None,
            ivbuf, len(iv), target, len(target), ctypes.byref(written), 0)
        if status != 0:
            raise ValueError('AES decryption failed; account/cache may not match')
        return target.raw[:written.value]
    finally:
        bcrypt.BCryptDestroyKey(key_handle)


def _macos_aes(cipher, key, iv):
    global _mac_crypto
    if _mac_crypto is None:
        import ctypes as C
        crypto = C.CDLL('/usr/lib/system/libcommonCrypto.dylib')
        crypto.CCCrypt.argtypes = [C.c_uint, C.c_uint, C.c_uint, C.c_void_p,
            C.c_size_t, C.c_void_p, C.c_void_p, C.c_size_t, C.c_void_p,
            C.c_size_t, C.POINTER(C.c_size_t)]
        crypto.CCCrypt.restype = C.c_int
        _mac_crypto = crypto
    crypto = _mac_crypto
    import ctypes as C
    secret = C.create_string_buffer(key)
    source = C.create_string_buffer(cipher)
    ivbuf = C.create_string_buffer(iv)
    target = C.create_string_buffer(len(cipher) + 16)
    written = C.c_size_t()
    status = crypto.CCCrypt(1, 0, 1, secret, len(key), ivbuf, source,
                            len(cipher), target, len(target), C.byref(written))
    if status:
        raise ValueError('AES decryption failed; account/cache may not match')
    return target.raw[:written.value]


def aes_cbc(cipher, key, iv=None):
    """Decrypt AES-CBC with PKCS#7 padding; mirrors CommonCrypto behaviour."""
    if len(key) not in (16, 24, 32) or len(cipher) % 16:
        raise ValueError('Invalid AES input lengths')
    iv = iv or b'\x00' * 16
    if IS_WINDOWS:
        try:
            return _windows_aes(cipher, key, iv)
        except (OSError, ValueError):
            return _aes_cbc_python(cipher, key, iv)
    if sys.platform == 'darwin':
        try:
            return _macos_aes(cipher, key, iv)
        except (OSError, ValueError):
            return _aes_cbc_python(cipher, key, iv)
    return _aes_cbc_python(cipher, key, iv)
