"""Shared state location and an exclusive GUI/CLI writer session."""
from contextlib import contextmanager
import json
import msvcrt
import os
from pathlib import Path


class BusyError(RuntimeError):
    pass


def state_path():
    return Path(os.getenv('LOCALAPPDATA', str(Path.home()))) / 'WeReadExporter/desktop_state.json'


def destination_for(state, output, output_format):
    destination = state.setdefault('destinations', {}).setdefault(str(output), {'exports': {}, 'failures': {}})
    if output_format == 'epub':
        return destination
    return destination.setdefault('formats', {}).setdefault(output_format, {'exports': {}, 'failures': {}})


@contextmanager
def writer_session(path):
    lock_path = Path(path).with_suffix('.lock')
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open('a+b') as lock:
        if lock.tell() == 0:
            lock.write(b'\0')
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise BusyError('桌面助手或另一个 CLI 正在使用导出记录，请退出桌面助手或等待当前导出完成后重试') from exc
        try:
            yield
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def save_state(path, state):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(state, ensure_ascii=False, indent=2), 'utf-8')
    temp.replace(path)
