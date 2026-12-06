"""Windows library state and export scheduling, following the Mac app behavior."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache, partial
import json
from pathlib import Path
import re
import time
import unicodedata

from text_export import FORMATS, existing_export
from win_library import Book, CacheNotFound, CatalogueUpdating, export, export_with_time, find_disk, scan
from win_state import destination_for, state_path as default_state_path, save_state

FILTERS = ('全部', '待导出', '未就绪', '已导出', '导出失败')
SORTS = ('未导出优先', '书名排序', '本机加入', '最近导出')


@lru_cache(maxsize=4096)
def normalized(text):
    return ''.join(c for c in unicodedata.normalize('NFKD', text).casefold()
                   if not unicodedata.combining(c))


@lru_cache(maxsize=4096)
def title_key(title):
    return tuple((1, int(part)) if part.isdecimal() else (0, part)
                 for part in re.split(r'(\d+)', normalized(title)))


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
        cache_path = settings.get('cache_path')
        self.cache_path = Path(cache_path) if isinstance(cache_path, str) and cache_path else None
        self.auto = bool(settings.get('auto', True))
        self.limit = min(8, max(1, int(settings.get('limit', 3))))
        self.output_format = settings.get('output_format', 'epub')
        if self.output_format not in FORMATS:
            self.output_format = 'epub'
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
        self.cache_needed = False
        self.closing = False
        self.message, self.error, self.last_checked = '正在读取本机下载…', '', ''
        self.save_error, self._retry_save_at = '', 0
        self.revision = 0
        self.restore_history()

    def restore_history(self):
        # Exported books remain available while the local cache is being scanned.
        self.books = []
        for saved in self.destination['exports'].values():
            if path := existing_export(saved):
                book = Book(**saved)
                book.set_export(path, exported_at=saved.get('exported_at'))
                self.books.append(book)

    @property
    def destination(self):
        return destination_for(self.state, self.output, self.output_format)

    @property
    def failures(self):
        return self.destination['failures']

    @property
    def busy(self):
        return self.scanning is not None or bool(self.active)

    def save(self):
        self.state['settings'] = {'output': str(self.output), 'auto': self.auto, 'limit': self.limit,
                                  'output_format': self.output_format}
        if self.cache_path is not None:
            self.state['settings']['cache_path'] = str(self.cache_path)
        error = ''
        try:
            save_state(self.state_path, self.state)
        except OSError as exc:
            error = f'无法保存导出记录 · {exc}'
            self._retry_save_at = self.clock() + 2
        if error != self.save_error:
            self.save_error = error
            self.revision += 1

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
            return '原缓存已移除，导出文件已保留'
        if book.exported and book.warnings:
            return '已导出 · ' + '；'.join(book.warnings)
        return book.issue or ('已导出' if book.exported else '下载完成，可导出')

    def query(self, category='全部', search='', sort=SORTS[0]):
        terms = normalized(search).split()

        def matches(book):
            searchable = normalized(book.title + ' ' + book.author)
            return all(term in searchable for term in terms)

        books = [b for b in self.books if (category == '全部' or self.category(b) == category)
                 and (not terms or matches(b))]
        priorities = {'待导出': 0, '导出失败': 1, '未就绪': 2, '已导出': 3}

        def key(book):
            if sort == '未导出优先':
                order = priorities[self.category(book)], -book.exported_at
            elif sort == '本机加入':
                order = (-book.cached_at,)
            elif sort == '最近导出':
                order = not book.exported, -book.exported_at
            else:
                order = ()
            return order, title_key(book.title), book.id

        return sorted(books, key=key)

    def refresh(self):
        if self.busy or self.batch_running or self.closing:
            return
        options = {'cache_path': self.cache_path} if self.cache_path is not None else {}
        self.scanning = self.pool.submit(self.scanner, **options)
        self.message = '正在读取本机下载…'
        self.revision += 1

    def _accept_scan(self, books):
        exports = self.destination['exports']
        ids = {b.id for b in books}
        for book in books:
            saved = exports.get(book.id, {})
            path = existing_export(saved) if saved.get('fingerprint') == book.fingerprint else ''
            book.set_export(path, exported_at=saved.get('exported_at'))
            if book.exported:
                book.warnings = list(saved.get('warnings', []))
        for identity, saved in exports.items():
            if identity not in ids and (path := existing_export(saved)):
                book = Book(**saved)
                book.issue = '原缓存已移除，导出文件已保留'
                book.source_cached = False
                book.set_export(path, exported_at=saved.get('exported_at'))
                books.append(book)
        self.books = books
        valid = {b.id for b in books if not b.exported and
                 self.failures.get(b.id, {}).get('fingerprint') == b.fingerprint}
        old_failures = self.failures
        self.destination['failures'] = {i: f for i, f in old_failures.items() if i in valid}
        self.permission_needed = False
        self.cache_needed = False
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
        if self.busy or self.batch_running or self.closing or self.cache_needed:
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
        options = {'output_format': self.output_format} if self.output_format != 'epub' else {}
        if self.cache_path is not None:
            options['cache_path'] = self.cache_path
        exporter = partial(self.exporter, **options) if options else self.exporter
        while self.queue and not self.stopped and not self.permission_needed and len(self.active) < self.limit:
            book = self.queue.popleft()
            future = self.pool.submit(export_with_time, exporter, book, self.output, self.clock)
            self.active[book.id] = (future, book)
            self.message = f'正在导出《{book.title}》…'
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
        self.reload_destination()

    def set_cache_path(self, path):
        if self.busy or self.batch_running or self.closing:
            return
        selected = find_disk(path) if path is not None else None
        if self.cache_path == selected:
            self.refresh()
            return
        self.cache_path = selected
        self.reload_destination()

    def set_format(self, output_format):
        if output_format not in FORMATS or output_format == self.output_format:
            return
        if self.busy or self.batch_running or self.closing:
            return
        self.output_format = output_format
        self.reload_destination()

    def reload_destination(self):
        self.previous.clear()
        self.retry_after.clear()
        self.restore_history()
        self.save()
        self.refresh()

    def _error(self, exc):
        if self.permission_needed and not isinstance(exc, PermissionError):
            return
        self.error = str(exc)
        self.permission_needed = isinstance(exc, PermissionError)
        self.cache_needed = isinstance(exc, CacheNotFound)
        self.message = '需要处理后重试'

    def tick(self):
        changed = False
        if self.scanning is not None and self.scanning.done():
            future, self.scanning = self.scanning, None
            try:
                self._accept_scan(future.result())
            except CatalogueUpdating:
                self.error = ''
                self.permission_needed = False
                self.cache_needed = False
                self.message = '微信读书目录正在更新，稍后会自动重试'
            except CacheNotFound as exc:
                self.permission_needed = False
                self._error(exc)
            except Exception as exc:
                self._error(exc)
            changed = True
        finished = False
        for identity, (future, book) in list(self.active.items()):
            if not future.done():
                continue
            del self.active[identity]
            self.completed += 1
            try:
                path, exported_at = future.result()
                book.set_export(path, exported_at=exported_at)
                self.destination['exports'][identity] = book.export_record()
                self.failures.pop(identity, None)
                self.retry_after.pop(identity, None)
            except Exception as exc:
                self.failed += 1
                self._error(exc)
                self.failures[identity] = {'fingerprint': book.fingerprint, 'message': str(exc)}
                self.retry_after[identity] = self.clock() + 120
                if self.permission_needed:
                    self.queue.clear()
            finished = True
        if self.batch_running:
            self._advance()
        if finished or (self.save_error and self.clock() >= self._retry_save_at):
            self.save()
        if changed or finished:
            self.revision += 1

    def close(self):
        self.queue.clear()
        if self.save_error:
            self.save()
        self.pool.shutdown(wait=False)
