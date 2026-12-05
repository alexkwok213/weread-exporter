"""Windows library state and export scheduling, following the Mac app behavior."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from functools import partial
import json
from pathlib import Path
import re
import time
import unicodedata

from win_library import Book, scan, export
from win_state import state_path as default_state_path, save_state

FILTERS = ('全部', '待导出', '未就绪', '已导出', '导出失败')
SORTS = ('未导出优先', '书名排序')


def normalized(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text).casefold()
                   if not unicodedata.combining(c))


class Model:
    def __init__(self, state_path=None, scanner=None, exporter=export, clock=time.time):
        self.state_path = state_path or default_state_path()
        try:
            self.state = json.loads(self.state_path.read_text('utf-8'))
        except (FileNotFoundError, ValueError):
            self.state = {}
        settings = self.state.setdefault('settings', {})
        default = str(Path.home() / 'Downloads/微信读书导出')
        self.output = Path(settings.get('output', default)).resolve()
        self.auto = bool(settings.get('auto', True))
        self.limit = min(8, max(1, int(settings.get('limit', 3))))
        self.scanner = (partial(scan, cache_file=self.state_path.with_name('scan_cache_v1.json'))
                        if scanner is None else scanner)
        self.exporter, self.clock = exporter, clock
        self.pool = ThreadPoolExecutor(max_workers=8)
        self.books, self.previous, self.retry_after = [], {}, {}
        self.active, self.queue = {}, deque()
        self.scanning = None
        self.batch_running = False
        self.total = self.completed = self.failed = 0
        self.stopped = self.permission_needed = False
        self.closing = False
        self.message, self.error, self.last_checked = '正在读取本机下载…', '', ''
        self.revision = 0
        # Valid EPUB history is available before a large cache scan finishes.
        for saved in self.destination['exports'].values():
            if Path(saved.get('epub', '')).is_file():
                book = Book(**saved)
                book.exported = True
                self.books.append(book)

    @property
    def destination(self):
        return self.state.setdefault('destinations', {}).setdefault(str(self.output), {'exports': {}, 'failures': {}})

    @property
    def failures(self):
        return self.destination['failures']

    @property
    def busy(self):
        return self.scanning is not None or bool(self.active)

    def save(self):
        self.state['settings'] = {'output': str(self.output), 'auto': self.auto, 'limit': self.limit}
        save_state(self.state_path, self.state)

    def category(self, book):
        if book.exported:
            return '已导出'
        if book.id in self.failures:
            return '导出失败'
        return '待导出' if book.ready else '未就绪'

    def status(self, book):
        return '正在导出…' if book.id in self.active else self.category(book)

    def detail(self, book):
        if book.id in self.failures:
            return self.failures[book.id]['message']
        if not book.source_cached:
            return '原缓存已移除，EPUB 已保留'
        if book.exported and book.warnings:
            return '已导出 · ' + '；'.join(book.warnings)
        return book.issue or ('已导出' if book.exported else '下载完成，可导出')

    def query(self, category='全部', search='', sort='未导出优先'):
        terms = normalized(search).split()
        books = [b for b in self.books if (category == '全部' or self.category(b) == category)
                 and all(term in normalized(b.title + ' ' + b.author) for term in terms)]
        priorities = {'待导出': 0, '导出失败': 1, '未就绪': 2, '已导出': 3}
        def key(book):
            title = tuple((1, int(t)) if t.isdigit() else (0, t)
                          for t in re.split(r'(\d+)', normalized(book.title)))
            return (priorities[self.category(book)] if sort == SORTS[0] else 0, title, book.id)
        return sorted(books, key=key)

    def refresh(self):
        if self.busy or self.batch_running or self.closing:
            return
        self.scanning = self.pool.submit(self.scanner)
        self.message = '正在读取本机下载…'
        self.revision += 1

    def _accept_scan(self, books):
        exports = self.destination['exports']
        ids = {b.id for b in books}
        for book in books:
            saved = exports.get(book.id, {})
            book.exported = saved.get('fingerprint') == book.fingerprint and Path(saved.get('epub', '')).is_file()
            book.epub = saved['epub'] if book.exported else ''
            if book.exported:
                book.warnings = list(saved.get('warnings', []))
        for identity, saved in exports.items():
            if identity not in ids and Path(saved.get('epub', '')).is_file():
                book = Book(**saved)
                book.issue = '原缓存已移除，EPUB 已保留'
                book.source_cached, book.exported = False, True
                books.append(book)
        self.books = books
        valid = {b.id for b in books if not b.exported and
                 self.failures.get(b.id, {}).get('fingerprint') == b.fingerprint}
        old_failures = self.failures
        self.destination['failures'] = {i: f for i, f in old_failures.items() if i in valid}
        self.permission_needed = False
        self.error = ''
        self.last_checked = time.strftime('%H:%M:%S', time.localtime(self.clock()))
        self.message = f'已识别 {len(books)} 本书（含历史导出）' if books else '尚未发现本机下载的电子书'
        stable = [b for b in books if b.ready and not b.exported and
                  self.previous.get(b.id) == b.fingerprint and self.retry_after.get(b.id, 0) <= self.clock()]
        self.previous = {b.id: b.fingerprint for b in books}
        if self.failures != old_failures:
            self.save()
        if self.auto and not self.closing:
            self.start_batch(stable)

    def start_batch(self, books):
        if self.busy or self.batch_running or self.closing:
            return
        unique = {b.id: b for b in books if b.ready and not b.exported}
        if not unique:
            return
        self.queue = deque(unique.values())
        self.total, self.completed, self.failed = len(self.queue), 0, 0
        self.stopped = self.permission_needed = False
        self.batch_running = True
        self.error = ''
        self._advance()
        self.revision += 1

    def _advance(self):
        while self.queue and not self.stopped and not self.permission_needed and len(self.active) < self.limit:
            book = self.queue.popleft()
            future = self.pool.submit(self.exporter, book, self.output)
            self.active[book.id] = (future, book)
            self.message = f'正在导出《{book.title}》并整理配图…'
        if self.batch_running and not self.active:
            self.batch_running = False
            if not self.permission_needed:
                self.message = (f'已停止排队，已完成 {self.completed} 本' if self.stopped else
                                f'批量完成，成功 {self.completed - self.failed} 本，失败 {self.failed} 本')
                self.error = f'{self.failed} 本导出失败，请到“导出失败”分类查看并重试。' if self.failed else ''

    def stop_batch(self):
        self.queue.clear()
        self.stopped = True
        self.message = '已停止排队，正在导出的书籍会继续完成'
        self._advance()
        self.revision += 1

    def set_limit(self, limit):
        self.limit = min(8, max(1, int(limit)))
        self.save()
        if self.batch_running:
            self._advance()
        self.revision += 1

    def set_auto(self, enabled):
        self.auto = bool(enabled)
        self.save()

    def set_output(self, path):
        if self.busy or self.batch_running:
            return
        self.output = Path(path).resolve()
        self.previous.clear()
        self.retry_after.clear()
        self.books = []
        self.save()
        self.refresh()

    def _error(self, exc):
        if self.permission_needed and not isinstance(exc, PermissionError):
            return
        self.error = str(exc)
        self.permission_needed = isinstance(exc, PermissionError)
        self.message = '需要处理后重试'

    def tick(self):
        changed = False
        if self.scanning is not None and self.scanning.done():
            future, self.scanning = self.scanning, None
            try:
                self._accept_scan(future.result())
            except Exception as exc:
                self._error(exc)
            changed = True
        for identity, (future, book) in list(self.active.items()):
            if not future.done():
                continue
            del self.active[identity]
            self.completed += 1
            try:
                path = future.result()
                book.exported, book.epub = True, str(path)
                self.destination['exports'][identity] = asdict(book)
                self.failures.pop(identity, None)
                self.retry_after.pop(identity, None)
            except Exception as exc:
                self.failed += 1
                self._error(exc)
                self.failures[identity] = {'fingerprint': book.fingerprint, 'message': str(exc)}
                self.retry_after[identity] = self.clock() + 120
                if self.permission_needed:
                    self.queue.clear()
            self.save()
            changed = True
        if self.batch_running:
            self._advance()
        if changed:
            self.revision += 1

    def close(self):
        self.queue.clear()
        self.pool.shutdown(wait=False)
