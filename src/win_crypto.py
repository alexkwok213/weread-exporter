"""Decode Android WeRead .res containers belonging to the current local account."""
import io
from functools import lru_cache
import struct
from zipfile import ZipFile

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.padding import PKCS7


# The Android cache format applies this byte permutation to the repeated account
# identifier before using its first/last 16 bytes as the AES key/IV.
REMAP = bytes.fromhex(
    '34ca55401db693c63130293532a7b811c2b516fa8bb124a4109004e908f83b8a9c'
    '8c44f9bc5c69e2a1dad2d37589f71e2d5056d77253bf22fb200f012e45876e664'
    '8f2e0cdfe67a943f49451cea54aee13268eccaa33145d0e39bbcf912b814dea99'
    'ec1a2c85c5d936744b18e1f13d9d419fb4170dd64cbedcaf972877f062ff71c1c'
    '8278f6c68a89be6591c1b1209984e3f063700ba1f0a192fc9d5d057496ffd25e'
    '4610c42cb96645fdbad60238d9a6dc3c45e3eb9926abd5b077f7695ed4fab847a'
    '80e778c7e5eb73836bfc38467d4765b352633a05d1efa3a6de9e3c02aeb27ba0'
    'f6f32ac0ac86035a540bf582d47ee3dfb0d8dd21e87c88a2795870b715'
)


def decode_package(blob, account):
    """Return ZIP members after AES password unwrapping and ZipCrypto CRC checks."""
    return _decode_package(bytes(blob), account).copy()


@lru_cache(maxsize=128)
def _decode_package(blob, account):
    # Repeated 15-second scans reuse verified segments only when every source
    # byte and the account match. Nothing is written outside the export folder.
    if len(blob) < 12 or blob[:4] != b'\xa3\x44\xfe\x40':
        raise ValueError('分段包头无效')
    count = struct.unpack_from('>I', blob, 4)[0]
    offset = 8 + count * 4
    if not count or offset + 4 > len(blob):
        raise ValueError('分段包章节索引不完整')
    key_size = struct.unpack_from('>I', blob, offset)[0]
    key_start = offset + 4
    zip_start = key_start + key_size + 8
    if not key_size or key_size % 16 or zip_start > len(blob):
        raise ValueError('分段包密码头不完整')
    zip_size = struct.unpack_from('>Q', blob, zip_start - 8)[0]
    if zip_size != len(blob) - zip_start:
        raise ValueError('分段包尚未下载完整')
    if not account.isascii() or not account.isdigit():
        raise ValueError('账号标识无效')
    seed = (account.encode() * 32)[:32].translate(REMAP)
    decryptor = Cipher(algorithms.AES(seed[:16]), modes.CBC(seed[16:])).decryptor()
    padded = decryptor.update(blob[key_start:key_start + key_size]) + decryptor.finalize()
    unpadder = PKCS7(128).unpadder()
    try:
        password = unpadder.update(padded) + unpadder.finalize()
    except ValueError as exc:
        raise ValueError('无法解密分段包，请核对账号与缓存') from exc
    with ZipFile(io.BytesIO(blob[zip_start:])) as archive:
        return {item.filename: archive.read(item, password)
                for item in archive.infolist() if not item.is_dir()}
