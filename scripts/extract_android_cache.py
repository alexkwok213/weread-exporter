#!/usr/bin/env python3
"""Read-only helper: copy Android WeRead cache out of the Androws data.vhd.

This does NOT modify WeRead, its database, or the VHD. It attaches a copy of the
VHD read-only, reads the ext4 filesystem, and copies only catalogue databases,
book segment files, styles and KV data to a folder you choose.

Requires: Windows, administrator rights, `pip install ext4`.
"""
import argparse
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time


def long_path(path):
    """Expand 8.3 short paths so diskpart can reliably select the VHD."""
    import ctypes
    from ctypes import wintypes
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetLongPathNameW(str(path), buffer, len(buffer))
    return Path(buffer.value) if length else Path(path)


def detect_vhd():
    configured = os.environ.get('ANDROWS_DATA_VHD')
    if configured and Path(configured).is_file():
        return Path(configured)
    for drive in ('C', 'D', 'E'):
        candidate = Path(drive + ':/') / 'Program Files/Tencent/Androws/Image/data.vhd'
        if candidate.is_file():
            return candidate
    return None


def run_diskpart(lines):
    with tempfile.NamedTemporaryFile('w', suffix='.txt', delete=False, encoding='utf-8') as handle:
        handle.write('\n'.join(lines) + '\nexit\n')
        script = handle.name
    try:
        output = subprocess.run(['diskpart', '/s', script], capture_output=True,
                                text=True, check=True, encoding='mbcs', errors='replace')
        return output.stdout or ''
    finally:
        Path(script).unlink(missing_ok=True)


class AlignedStream:
    """Peekable, sector-aligned stream required by the ext4 reader on Windows."""

    align = 4096

    def __init__(self, raw, size):
        self.raw = raw
        self.size = size
        self.pos = 0

    def seek(self, offset, whence=os.SEEK_SET):
        if whence == os.SEEK_SET:
            self.pos = offset
        elif whence == os.SEEK_CUR:
            self.pos += offset
        elif whence == os.SEEK_END:
            self.pos = self.size + offset
        return self.pos

    def tell(self):
        return self.pos

    def read(self, size=-1):
        if size is None or size < 0:
            size = self.size - self.pos
        end = min(self.size, self.pos + size)
        out = bytearray()
        cur = self.pos
        while cur < end:
            start = (cur // self.align) * self.align
            length = ((end - start + self.align - 1) // self.align) * self.align
            self.raw.seek(start)
            block = self.raw.read(length)
            if not block:
                break
            take = min(end - cur, len(block) - (cur - start))
            if take <= 0:
                break
            out.extend(block[cur - start:cur - start + take])
            cur += take
        self.pos = end
        return bytes(out)

    def peek(self, size=-1):
        saved = self.pos
        try:
            return self.read(size)
        finally:
            self.pos = saved


def inode_times(inode):
    """Return (seconds, nanoseconds) of the inode's mtime."""
    seconds = int(getattr(inode, 'i_mtime', 0) or 0)
    extra = int(getattr(inode, 'i_mtime_extra', 0) or 0)
    return seconds, seconds * 10 ** 9 + (extra >> 2)


def copy_inode(volume, inode, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with inode.open() as source, destination.open('wb') as target:
        shutil.copyfileobj(source, target)
    # Keep the original mtime: the unpack order of a chapter package is the
    # only offline signal that pairs image files with the images in the text.
    seconds, nanos = inode_times(inode)
    if seconds:
        try:
            os.utime(destination, ns=(nanos, nanos))
        except OSError:
            pass


def walk(volume, inode, source_path, destination, wanted, records=None):
    for entry, file_type in inode.opendir():
        name = entry.name_str
        if not name or name in ('.', '..'):
            continue
        child = source_path.rstrip('/') + '/' + name
        target = destination / name
        if 'DIR' in str(file_type):
            if any(child == w or child.startswith(w + '/') for w in wanted) or not wanted:
                walk(volume, volume.inodes[entry.inode], child, target, wanted, records)
        elif 'REG_FILE' in str(file_type):
            if not wanted or any(child == w or child.startswith(w + '/') or w.startswith(child + '/') for w in wanted):
                source_inode = volume.inodes[entry.inode]
                copy_inode(volume, source_inode, target)
                if records is not None:
                    _, nanos = inode_times(source_inode)
                    records.append({'path': target, 'inode': entry.inode,
                                    'mtime_ns': nanos})


IMAGE_NAME = re.compile(r'^[0-9a-f]{64}$')


def write_image_indexes(records):
    """Write a per-book file-order index used to pair images with the markup."""
    grouped = {}
    for record in records:
        if IMAGE_NAME.match(record['path'].name):
            grouped.setdefault(record['path'].parent, {})[record['path'].name] = {
                'inode': record['inode'], 'mtime_ns': record['mtime_ns'],
            }
    for folder, entries in grouped.items():
        try:
            (folder / '_image_index.json').write_text(
                json.dumps(entries, ensure_ascii=False, indent=1), 'utf-8')
        except OSError:
            pass


def write_status(path, **fields):
    """Record progress so the local UI can show what the extraction is doing."""
    if not path:
        return
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {'pid': os.getpid(), 'updated': time.time()}
        payload.update(fields)
        path.write_text(json.dumps(payload, ensure_ascii=False), 'utf-8')
    except OSError:
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vhd', type=Path, help='Androws data.vhd 路径（默认自动检测）')
    parser.add_argument('--output', type=Path, required=True, help='只读提取的目标目录')
    parser.add_argument('--status-file', type=Path, help='运行状态 JSON（供本地界面读取）')
    args = parser.parse_args()
    status = args.status_file
    write_status(status, state='running', output=str(args.output))
    if os.name != 'nt':
        write_status(status, state='error', message='该脚本仅适用于 Windows')
        parser.error('该脚本仅适用于 Windows')
    if not hasattr(os, 'startfile'):
        write_status(status, state='error', message='请在 Windows 原生 Python 中运行')
        parser.error('请在 Windows 原生 Python 中运行')
    try:
        import ctypes
        if ctypes.windll.shell32.IsUserAnAdmin() != 1:
            write_status(status, state='error', message='需要管理员权限')
            parser.error('需要以管理员身份运行（挂载 VHD 副本需要管理员权限）')
        import ext4  # noqa: F401
    except ImportError:
        write_status(status, state='error', message='缺少 ext4 读取库')
        parser.error('缺少 ext4 读取库：python -m pip install ext4')

    vhd = (args.vhd or detect_vhd())
    if vhd is None or not vhd.is_file():
        write_status(status, state='error', message='找不到 Androws data.vhd')
        parser.error('找不到 Androws data.vhd，请用 --vhd 指定')
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    workspace = Path(tempfile.mkdtemp(prefix='weread-vhd-'))
    raw_copy = workspace / 'data-copy.vhd'
    copy = raw_copy
    disk_number = None
    attached = False
    try:
        print('复制虚拟机磁盘（只读检查用）…')
        shutil.copy2(vhd, raw_copy)
        copy = long_path(raw_copy)
        text = run_diskpart(['select vdisk file="' + str(copy) + '"', 'attach vdisk readonly', 'list disk'])
        attached = True
        match = re.search(r'(?m)^\s*\*\s*(?:磁盘|Disk)\s+(\d+)\b', text) or \
                re.search(r'(?m)^\s*(?:磁盘|Disk)\s+(\d+)\b', text)
        if not match:
            raise RuntimeError('无法确定挂载后的磁盘编号：\n' + text)
        disk_number = int(match.group(1))
        from ext4 import Volume
        with open(r'\\.\PhysicalDrive' + str(disk_number), 'rb', buffering=0) as raw:
            raw.seek(1024)
            superblock = raw.read(1024)
            if superblock[56:58] != b'\x53\xef':
                raise RuntimeError('挂载的磁盘不是 ext4 文件系统')
            blocks = int.from_bytes(superblock[4:8], 'little')
            volume = Volume(AlignedStream(raw, blocks * 4096), offset=0)

            database = '/data/com.tencent.weread/databases'
            accounts = []
            try:
                accounts = [e.name_str for e, t in volume.inode_at(database).opendir()
                            if e.name_str.isdigit()]
            except FileNotFoundError:
                pass
            if not accounts:
                print('未发现账号目录；微信读书可能尚未下载任何书籍。')
                write_status(status, state='done', output=str(output), accounts=[])
                return
            for account in accounts:
                base = database + '/' + account
                wanted = [base + '/WRBook', base + '/WRReader']
                for suffix in ('-wal', '-shm'):
                    wanted.append(base + '/WRBook' + suffix)
                    wanted.append(base + '/WRReader' + suffix)
                for name in ('books', 'style', 'kv'):
                    wanted.append(base + '/' + name)
                print('提取账号', account, '…')
                records = []
                walk(volume, volume.inode_at(base), base, output / account, wanted, records)
                write_image_indexes(records)
            print('完成，文件已复制到：' + str(output))
            write_status(status, state='done', output=str(output), accounts=accounts)
    except Exception as error:
        write_status(status, state='error', output=str(output), message=str(error))
        raise
    finally:
        if attached:
            try:
                run_diskpart(['select vdisk file="' + str(copy) + '"', 'detach vdisk'])
            except subprocess.CalledProcessError:
                print('警告：卸载虚拟磁盘失败，请手动运行 diskpart 分离 ' + str(copy), file=sys.stderr)
        shutil.rmtree(workspace, ignore_errors=True)


if __name__ == '__main__':
    main()
