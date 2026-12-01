"""Match Android WeRead image files to the image URLs referenced by chapters.

Why this exists
---------------
The Android client stores a book's images next to the chapters under a
64-character hexadecimal name (for example
``0e095570316ec3a45b3fd9ccdf1229e613e9639e97b8e797fcbeda17aeab1865``).
That name is **not** derived from the image URL: md5/sha1/sha256/sha512/
sha3/blake2/sm3 over the URL, over the URL path, over the file name and over
dozens of concatenation variants all produce different digests, and the name
is not the digest of the image bytes either.  It is not stored in ``WRReader``,
``WRBook``, their WAL files, the LevelDB stores under ``kv/`` or in any log.
It is a server-assigned resource id that arrives inside the per-chapter package
``https://res.weread.qq.com/wrco/tar_<bookKey>_<chapterUid>``; the client pairs
package entry *k* with the *k*-th image of that chapter.

An offline copy therefore cannot recover the id.  What it *can* recover is the
pairing itself, because:

* every ``<img>`` in the cached XHTML carries the original pixel geometry
  (``data-w`` and ``data-ratio``/``data-w-new``), and
* files unpacked from one chapter package are written in package order, so the
  creation order of the files mirrors reading order.

Grouping by exact geometry is unambiguous for most books; when two images share
the same geometry the creation order breaks the tie, which is exactly the rule
the client itself relies on.
"""
import struct

HEX_NAME = 64


def image_dimensions(blob):
    """Return ``(width, height)`` for JPEG/PNG/GIF/WebP/BMP, else ``None``."""
    try:
        return _jpeg_size(blob) or _png_size(blob) or _gif_size(blob) \
            or _webp_size(blob) or _bmp_size(blob)
    except (IndexError, struct.error, ValueError):
        return None


def _jpeg_size(blob):
    if not blob.startswith(b'\xff\xd8'):
        return None
    index = 2
    limit = len(blob) - 9
    while index < limit:
        if blob[index] != 0xFF:
            index += 1
            continue
        marker = blob[index + 1]
        if marker in (0xD8, 0xD9, 0x01) or 0xD0 <= marker <= 0xD7:
            index += 2
            continue
        length = struct.unpack('>H', blob[index + 2:index + 4])[0]
        if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7,
                      0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            height, width = struct.unpack('>HH', blob[index + 5:index + 9])
            return width, height
        index += 2 + length
    return None


def _png_size(blob):
    if not blob.startswith(b'\x89PNG\r\n\x1a\n') or blob[12:16] != b'IHDR':
        return None
    return struct.unpack('>II', blob[16:24])


def _gif_size(blob):
    if not blob.startswith((b'GIF87a', b'GIF89a')):
        return None
    return struct.unpack('<HH', blob[6:10])


def _webp_size(blob):
    if not (blob.startswith(b'RIFF') and blob[8:12] == b'WEBP'):
        return None
    chunk = blob[12:16]
    if chunk == b'VP8 ':
        return struct.unpack('<HH', blob[26:30])
    if chunk == b'VP8L':
        bits = struct.unpack('<I', blob[21:25])[0]
        return (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
    if chunk == b'VP8X':
        width = int.from_bytes(blob[24:27], 'little') + 1
        height = int.from_bytes(blob[27:30], 'little') + 1
        return width, height
    return None


def _bmp_size(blob):
    if not blob.startswith(b'BM') or len(blob) < 26:
        return None
    width, height = struct.unpack('<ii', blob[18:26])
    return abs(width), abs(height)


def hint_geometry(attributes):
    """Recover the original pixel size from an ``<img>`` tag's WeRead hints."""
    attributes = attributes or {}
    ratio = _to_float(str(attributes.get('data-ratio', '')).strip())
    width = _to_float(str(attributes.get('data-w', '')).replace('px', '').strip())
    height = _to_float(str(attributes.get('data-w-new', '')).replace('px', '').strip())
    if width is None and height is not None and ratio:
        width = height / ratio
    if height is None and width is not None and ratio:
        height = width * ratio
    if width is None or height is None or width <= 0 or height <= 0:
        return None
    return int(round(width)), int(round(height))


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _distance(left, right):
    return abs(left[0] - right[0]) + abs(left[1] - right[1])


def assign_images(requests, candidates, tolerance=0.25):
    """Pair ``requests`` (reading order) with ``candidates`` (creation order).

    ``requests``  — ``[{'key': str, 'size': (w, h) or None}]`` in reading order.
    ``candidates`` — ``[{'key': str, 'size': (w, h) or None}]`` in file order.

    Returns ``{request key: candidate key}`` covering as many requests as
    possible; unmatched requests are simply absent from the mapping.
    """
    mapping = {}
    remaining_requests = list(requests)
    remaining_candidates = list(candidates)

    # 1. Exact geometry groups: identical counts are paired in their own order.
    while True:
        request_groups = _group(remaining_requests)
        candidate_groups = _group(remaining_candidates)
        progressed = False
        for size, group in request_groups.items():
            if size is None:
                continue
            pool = candidate_groups.get(size)
            if not pool or len(pool) != len(group):
                continue
            for request, candidate in zip(group, pool):
                mapping[request['key']] = candidate['key']
            remaining_requests = [r for r in remaining_requests
                                  if r['key'] not in mapping]
            used = {mapping[r['key']] for r in group}
            remaining_candidates = [c for c in remaining_candidates
                                    if c['key'] not in used]
            progressed = True
            break
        if not progressed:
            break

    # 2. Nearest geometry for whatever is left, cheapest pair first.
    pairs = []
    for index, request in enumerate(remaining_requests):
        for position, candidate in enumerate(remaining_candidates):
            if request['size'] and candidate['size']:
                cost = _distance(request['size'], candidate['size'])
                limit = tolerance * max(request['size'][0] + request['size'][1], 1)
                if cost > limit:
                    continue
            else:
                cost = 1e6 + abs(index - position)
            pairs.append((cost, index, position))
    pairs.sort()
    taken_requests, taken_candidates = set(), set()
    for _, index, position in pairs:
        if index in taken_requests or position in taken_candidates:
            continue
        mapping[remaining_requests[index]['key']] = remaining_candidates[position]['key']
        taken_requests.add(index)
        taken_candidates.add(position)

    # 3. Anything still unmatched (no geometry hints at all) keeps file order.
    left_requests = [r for i, r in enumerate(remaining_requests) if i not in taken_requests]
    left_candidates = [c for i, c in enumerate(remaining_candidates)
                       if i not in taken_candidates]
    for request, candidate in zip(left_requests, left_candidates):
        mapping[request['key']] = candidate['key']
    return mapping


def _group(items):
    groups = {}
    for item in items:
        groups.setdefault(item.get('size'), []).append(item)
    return groups
