"""Native Windows interface matching the Mac exporter's layout and operations."""
import os
from pathlib import Path
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from win_library import find_disk
from win_model import Model, FILTERS, SORTS
from win_state import BusyError, state_path, writer_session

BG, MUTED = '#f5f5f7', '#68717e'
COLORS = {'待导出': '#147ad6', '已导出': '#21844a', '导出失败': '#c33c37',
          '未就绪': MUTED, '正在导出…': '#147ad6'}


class App:
    def __init__(self, root, model=None):
        self.root, self.model = root, model or Model()
        self.selected = None
        self.revision = -1
        self.visible = []
        self.row_widgets = {}
        self.empty = None
        root.title('微信读书导出助手')
        root.geometry('960x680')
        root.minsize(800, 570)
        root.configure(bg=BG)
        style = ttk.Style()
        if 'vista' in style.theme_names():
            style.theme_use('vista')
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG, font=('Microsoft YaHei UI', 9))
        style.configure('TCheckbutton', background=BG)
        style.configure('Title.TLabel', font=('Microsoft YaHei UI', 16, 'bold'))
        style.configure('Muted.TLabel', foreground=MUTED)
        style.configure('Error.TLabel', foreground=COLORS['导出失败'])
        style.configure('Toolbutton', anchor='center')
        self.wrap = ttk.Frame(root, padding=20)
        self.wrap.pack(fill='both', expand=True)
        top = ttk.Frame(self.wrap)
        top.pack(fill='x')
        icon = tk.Canvas(top, width=34, height=34, bg=BG, highlightthickness=0)
        icon.pack(side='left', padx=(0, 12))
        for x, h, color in [(2, 26, '#2186df'), (13, 31, '#147ad6'), (24, 23, '#71abe3')]:
            icon.create_rectangle(x, 33-h, x+7, 33, fill=color, outline=color)
            icon.create_line(x+2, 31-h, x+5, 31-h, fill='white')
        title = ttk.Frame(top)
        title.pack(side='left')
        ttk.Label(title, text='微信读书导出助手', style='Title.TLabel').pack(anchor='w')
        self.summary = ttk.Label(title, style='Muted.TLabel')
        self.summary.pack(anchor='w', pady=(3, 0))
        self.refresh = ttk.Button(top, text='刷新书籍', command=self.refresh_books)
        self.refresh.pack(side='right')
        self.auto_var = tk.BooleanVar(value=self.model.auto)
        ttk.Checkbutton(top, text='自动导出', variable=self.auto_var,
                        command=lambda: self.model.set_auto(self.auto_var.get())).pack(side='right', padx=12)
        self.limit_var = tk.StringVar(value=f'{self.model.limit} 本')
        limit = ttk.Combobox(top, textvariable=self.limit_var, values=tuple(f'{i} 本' for i in range(1, 9)),
                             width=5, state='readonly')
        limit.pack(side='right')
        limit.bind('<<ComboboxSelected>>', self.limit_changed)
        ttk.Label(top, text='同时导出').pack(side='right', padx=(12, 6))
        ttk.Separator(self.wrap).pack(fill='x', pady=12)
        tabs = ttk.Frame(self.wrap)
        tabs.pack(fill='x')
        self.filter_var = tk.StringVar(value='全部')
        self.tabs = {}
        for index, category in enumerate(FILTERS):
            tabs.columnconfigure(index, weight=1, uniform='tabs')
            btn = ttk.Radiobutton(tabs, variable=self.filter_var, value=category,
                                  style='Toolbutton', command=self.render)
            btn.grid(row=0, column=index, sticky='ew', padx=(0 if index == 0 else 2, 0))
            self.tabs[category] = btn
        search = ttk.Frame(self.wrap)
        search.pack(fill='x', pady=(12, 8))
        self.search_var = tk.StringVar()
        entry = ttk.Entry(search, textvariable=self.search_var)
        entry.pack(side='left', fill='x', expand=True)
        entry.bind('<Escape>', lambda e: self.search_var.set(''))
        self.search_var.trace_add('write', lambda *_: self.render())
        ttk.Button(search, text='清除', width=5, command=lambda: self.search_var.set('')).pack(side='left', padx=(4, 12))
        self.sort_var = tk.StringVar(value=SORTS[0])
        sort = ttk.Combobox(search, textvariable=self.sort_var, values=SORTS, width=12, state='readonly')
        sort.pack(side='left')
        sort.bind('<<ComboboxSelected>>', lambda e: self.render())
        self.batch = ttk.Button(search, command=self.export_list)
        self.batch.pack(side='right', padx=(12, 0))
        self.count = ttk.Label(self.wrap, style='Muted.TLabel')
        self.count.pack(anchor='w', pady=(0, 6))
        table = tk.Frame(self.wrap, bg='#d5d9df', bd=1)
        table.pack(fill='both', expand=True)
        header = tk.Frame(table, bg='#edf0f4', padx=12, pady=7)
        header.pack(fill='x', padx=(0, 17))
        self.columns(header)
        for i, label in enumerate(('书名', '作者', '状态', '操作')):
            tk.Label(header, text=label, anchor='w', bg='#edf0f4', fg=MUTED,
                     font=('Microsoft YaHei UI', 9), width=1).grid(row=0, column=i, sticky='ew', padx=(0, 8))
        self.canvas = tk.Canvas(table, highlightthickness=0, bg='white', height=200)
        scrollbar = ttk.Scrollbar(table, orient='vertical', command=self.canvas.yview)
        scrollbar.pack(side='right', fill='y')
        self.canvas.configure(yscrollcommand=scrollbar.set)
        self.canvas.pack(fill='both', expand=True)
        self.rows = tk.Frame(self.canvas, bg='white')
        self.window = self.canvas.create_window(0, 0, window=self.rows, anchor='nw')
        self.rows.bind('<Configure>', lambda e: self.canvas.configure(scrollregion=self.canvas.bbox('all')))
        self.canvas.bind('<Configure>', lambda e: self.canvas.itemconfigure(self.window, width=e.width))
        self.canvas.bind('<MouseWheel>', self.wheel)
        self.canvas.bind('<Up>', lambda e: self.move_selection(-1))
        self.canvas.bind('<Down>', lambda e: self.move_selection(1))
        self.canvas.bind('<Return>', lambda e: self.row_action(self.selected_book()))
        ttk.Separator(self.wrap).pack(fill='x', pady=12)
        self.detail = ttk.Label(self.wrap, style='Muted.TLabel', wraplength=880)
        self.detail.pack(fill='x', anchor='w', pady=(0, 5))
        self.progress_row = ttk.Frame(self.wrap)
        self.progress = ttk.Progressbar(self.progress_row, length=180, mode='determinate')
        self.progress.pack(side='left')
        self.progress_text = ttk.Label(self.progress_row)
        self.progress_text.pack(side='left', padx=10)
        ttk.Button(self.progress_row, text='停止排队', command=self.stop_batch).pack(side='right')
        self.message = ttk.Label(self.wrap, wraplength=880)
        self.message.pack(fill='x', pady=3)
        self.error_row = ttk.Frame(self.wrap)
        self.error = ttk.Label(self.error_row, style='Error.TLabel', wraplength=680)
        self.error.pack(side='left', fill='x', expand=True)
        self.error_action = ttk.Button(self.error_row, command=self.handle_error)
        self.error_action.pack(side='right', padx=(12, 0))
        self.show_app = ttk.Button(self.error_row, text='显示此应用', command=lambda:
                                   subprocess.Popen(['explorer.exe', '/select,', sys.executable if getattr(sys, 'frozen', False) else str(Path(__file__).resolve())]))
        bottom = ttk.Frame(self.wrap)
        bottom.pack(fill='x', pady=(8, 0))
        self.location = ttk.Label(bottom, style='Muted.TLabel', width=1)
        self.location.pack(side='left', fill='x', expand=True)
        ttk.Button(bottom, text='打开文件夹', command=self.open_folder).pack(side='right')
        self.choose = ttk.Button(bottom, text='更改', command=self.change_folder)
        self.choose.pack(side='right', padx=8)
        self.last_checked = ttk.Label(self.wrap, style='Muted.TLabel')
        self.last_checked.pack(anchor='w', pady=(5, 0))
        self.wrap.bind('<Configure>', self.resize)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.refresh_books()
        root.after(100, self.poll)
        root.after(15000, self.auto_refresh)

    @staticmethod
    def columns(frame):
        for index, (minimum, weight) in enumerate(((190, 5), (85, 2), (140, 3), (85, 0))):
            frame.columnconfigure(index, minsize=minimum, weight=weight)

    def resize(self, event):
        if event.widget == self.wrap:
            self.detail.configure(wraplength=max(400, event.width-40))
            self.message.configure(wraplength=max(400, event.width-40))
            self.error.configure(wraplength=max(350, event.width-180))

    def wheel(self, event):
        self.canvas.yview_scroll(-int(event.delta / 120), 'units')
        return 'break'

    def selected_book(self):
        return next((b for b in self.visible if b.id == self.selected), None)

    def select(self, book):
        self.selected = book.id
        self.canvas.focus_set()
        self.render()

    def move_selection(self, step):
        if self.visible:
            index = next((i for i, b in enumerate(self.visible) if b.id == self.selected), -1)
            self.select(self.visible[min(len(self.visible)-1, max(0, index+step))])

    def render(self):
        m = self.model
        old_scroll = self.canvas.yview()[0]
        self.visible = m.query(self.filter_var.get(), self.search_var.get(), self.sort_var.get())
        exported = sum(b.exported for b in m.books)
        self.summary.config(text=f'共 {len(m.books)} 本 · 已导出 {exported} 本')
        for category, button in self.tabs.items():
            count = len(m.books) if category == '全部' else sum(m.category(b) == category for b in m.books)
            button.config(text=f'{category}  {count}')
        candidates = [b for b in self.visible if b.ready and not b.exported]
        blocked = m.busy or m.batch_running
        self.batch.config(text=f'导出当前列表（{len(candidates)}）', state='disabled' if blocked or not candidates else 'normal')
        self.refresh.config(state='disabled' if blocked else 'normal')
        self.choose.config(state='disabled' if blocked else 'normal')
        self.count.config(text=f'显示 {len(self.visible)} / {len(m.books)} 本 · 搜索书名或作者')
        ids = {b.id for b in self.visible}
        for identity in list(self.row_widgets):
            if identity not in ids:
                self.row_widgets.pop(identity)[0].destroy()
        if self.empty:
            self.empty.destroy()
            self.empty = None
        if not self.visible:
            text = ('暂时无法读取微信读书缓存' if m.permission_needed else '先在微信读书中下载电子书') if not m.books else ('没有匹配的书籍' if self.search_var.get() else '此分类暂无书籍')
            self.empty = tk.Label(self.rows, text=text, bg='white', fg=MUTED,
                                  font=('Microsoft YaHei UI', 12), pady=65)
            self.empty.pack(fill='x')
        for index, book in enumerate(self.visible):
            bg = '#e7f0ff' if book.id == self.selected else ('white' if index % 2 == 0 else '#f7f8fa')
            if book.id not in self.row_widgets:
                row = tk.Frame(self.rows, padx=12, pady=8)
                self.columns(row)
                labels = []
                for col, color in enumerate(('#20242b', MUTED)):
                    label = tk.Label(row, fg=color, anchor='w', width=1,
                                     font=('Microsoft YaHei UI', 10 if col == 0 else 9))
                    label.grid(row=0, column=col, sticky='ew', padx=(0, 8))
                    labels.append(label)
                status = tk.Frame(row)
                status.grid(row=0, column=2, sticky='ew', padx=(0, 8))
                primary = tk.Label(status, anchor='w', font=('Microsoft YaHei UI', 9))
                primary.pack(fill='x')
                secondary = tk.Label(status, anchor='w', fg=MUTED, font=('Microsoft YaHei UI', 8))
                secondary.pack(fill='x')
                button = ttk.Button(row, width=8)
                button.grid(row=0, column=3, sticky='e')
                self.row_widgets[book.id] = row, labels, status, primary, secondary, button
                for widget in [row, status, primary, secondary] + labels:
                    widget.bind('<Button-1>', lambda e, b=book: self.select(b))
                    widget.bind('<MouseWheel>', self.wheel)
            row, labels, status, primary, secondary, button = self.row_widgets[book.id]
            row.pack_forget()
            row.pack(fill='x')
            for widget in [row, status, primary, secondary] + labels:
                widget.config(bg=bg)
            for label, text in zip(labels, (book.title, book.author)):
                label.config(text=text)
            primary.config(text=m.status(book), fg=COLORS[m.status(book)])
            text = f'{book.downloaded}/{book.expected} 个正文文件' if book.source_cached else '缓存已移除 · EPUB 已保留'
            secondary.config(text=text)
            action = '查看文件' if book.exported else ('重试' if book.id in m.failures else '导出')
            button.config(text=action, command=lambda b=book: self.row_action(b))
            button.config(state='normal' if book.exported or (book.ready and not blocked) else 'disabled')
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(old_scroll)
        selected = self.selected_book()
        self.detail.config(text=f'《{selected.title}》  {m.detail(selected)}' if selected else '',
                           foreground=COLORS['导出失败'] if selected and selected.id in m.failures else MUTED)
        self.message.config(text=m.message)
        self.error.config(text=m.error)
        self.error_action.config(text='查看缓存位置' if m.permission_needed else '查看失败')
        self.error_row.pack_forget()
        if m.error:
            self.error_row.pack(fill='x', before=self.location.master, pady=3)
        self.show_app.pack_forget()
        if m.error and m.permission_needed:
            self.show_app.pack(side='right', padx=(8, 0))
        self.progress_row.pack_forget()
        if m.batch_running:
            self.progress_row.pack(fill='x', before=self.message, pady=(0, 6))
            self.progress.config(maximum=max(1, m.total), value=m.completed)
            self.progress_text.config(text=f'已完成 {m.completed}/{m.total} · 同时导出 {len(m.active)} 本')
        self.location.config(text='导出位置  ' + str(m.output))
        self.last_checked.config(text='上次检查  ' + m.last_checked if m.last_checked else '')
        self.revision = m.revision

    def refresh_books(self):
        self.model.refresh()
        self.render()

    def export_list(self):
        self.model.start_batch(self.visible)
        self.render()

    def row_action(self, book):
        if book is None:
            return
        if book.exported:
            subprocess.Popen(['explorer.exe', '/select,', str(Path(book.epub).resolve())])
        else:
            self.model.start_batch([book])
            self.render()

    def stop_batch(self):
        self.model.stop_batch()
        self.render()

    def limit_changed(self, event=None):
        self.model.set_limit(self.limit_var.get().split()[0])
        self.render()

    def handle_error(self):
        if self.model.permission_needed:
            try:
                os.startfile(find_disk().parent)
            except OSError as exc:
                self.model.error = str(exc)
        else:
            self.filter_var.set('导出失败')
            self.search_var.set('')
        self.render()

    def change_folder(self):
        folder = filedialog.askdirectory(initialdir=self.model.output)
        if folder:
            self.model.set_output(folder)
            self.render()

    def open_folder(self):
        try:
            self.model.output.mkdir(parents=True, exist_ok=True)
            os.startfile(self.model.output)
        except OSError as exc:
            self.model.error = str(exc)
            self.render()

    def auto_refresh(self):
        if self.model.auto:
            self.model.refresh()
        self.root.after(15000, self.auto_refresh)

    def poll(self):
        self.model.tick()
        if self.model.closing and not self.model.busy:
            self.model.close()
            self.root.destroy()
            return
        if self.revision != self.model.revision:
            self.render()
        self.root.after(100, self.poll)

    def close(self):
        if self.model.busy:
            self.model.closing = True
            self.model.stop_batch()
            self.model.message = '正在完成当前任务，随后退出…'
            self.render()
        else:
            self.model.close()
            self.root.destroy()


def main():
    try:
        with writer_session(state_path()):
            root = tk.Tk()
            App(root)
            root.mainloop()
    except BusyError as exc:
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror('微信读书导出助手', str(exc), parent=root)
        root.destroy()
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
