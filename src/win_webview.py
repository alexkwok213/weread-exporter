"""State and commands for the Windows WebView2 desktop."""
from collections import Counter

from text_export import FORMATS
from win_frame import run_desktop
from win_model import FILTERS, SORTS
from win_state import state_path
from win_updates import VERSION


class LibraryView:
    def __init__(self, model):
        self.model = model
        self.category, self.search, self.sort = '全部', '', SORTS[0]

    def set_query(self, query):
        if not isinstance(query, dict):
            return
        category, search, sort = (query.get(key) for key in ('category', 'search', 'sort'))
        if category in FILTERS and isinstance(search, str) and sort in SORTS:
            self.category, self.search, self.sort = category, search, sort

    def books(self):
        return self.model.query(self.category, self.search, self.sort)

    def snapshot(self):
        m = self.model
        books = self.books()
        counts = Counter(m.category(book) for book in m.books)
        blocked = m.busy or m.batch_running or m.closing
        rows = [{'id': b.id, 'title': b.title, 'author': b.author,
                 'status': m.status(b), 'detail': m.detail(b),
                 'download': (f'{b.downloaded}/{b.expected} 个正文文件' if b.source_cached
                              else '缓存已移除 · 导出文件已保留'),
                 'action': '查看文件' if b.exported else '重试' if b.id in m.failures else '导出',
                 'enabled': b.exported or (b.ready and not blocked and not m.cache_needed)} for b in books]
        if m.permission_needed:
            empty = '暂时无法读取微信读书缓存'
        elif m.scanning or (not m.books and not m.last_checked and not m.error):
            empty = m.message
        elif not m.books:
            empty = '先在微信读书中下载电子书'
        else:
            empty = '没有匹配的书籍' if self.search else '此分类暂无书籍'
        return {'version': VERSION, 'books': rows, 'category': self.category, 'search': self.search, 'sort': self.sort,
                'filters': [{'label': category, 'count': len(m.books) if category == '全部' else counts[category]}
                            for category in FILTERS],
                'sorts': SORTS, 'formats': FORMATS, 'format': m.output_format,
                'total': len(m.books), 'exported': counts['已导出'],
                'candidates': sum(b.ready and not b.exported for b in books),
                'blocked': blocked, 'cacheNeeded': m.cache_needed, 'auto': m.auto, 'limit': m.limit,
                'output': str(m.output), 'message': m.message, 'empty': empty, 'checked': m.last_checked,
                'error': '\n'.join(filter(None, (m.error, m.save_error))),
                'errorAction': ('选择缓存文件' if m.cache_needed else '查看缓存位置' if m.permission_needed
                                else '查看失败' if m.failures else ''),
                'permissionNeeded': m.permission_needed,
                'progress': {'completed': m.completed, 'total': m.total, 'active': len(m.active)}
                if m.batch_running and not m.closing else None}

    def export_list(self):
        self.model.start_batch(self.books())

    def row_action(self, identity):
        book = next((b for b in self.books() if b.id == identity), None)
        if book is not None:
            if book.exported:
                return book.output_file
            self.model.start_batch([book])
        return None


def show_busy(error):
    from win_desktop import show_busy as show_tk_busy
    show_tk_busy(error)


def main():
    path = state_path()

    def launch(instance):
        from win_webview_host import run_webview
        result = run_webview(path, instance)
        if result is not None:
            return result
        from win_desktop import launch_tk
        return launch_tk(instance)

    return run_desktop(path, launch, show_busy)
