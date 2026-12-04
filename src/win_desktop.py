"""Native Windows launcher for the read-only Androws exporter."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from win_library import scan, export, export_all


class App:
    def __init__(self, root):
        self.root = root
        self.pool = ThreadPoolExecutor(max_workers=1)
        root.title('微信读书导出助手  ·  Windows')
        root.minsize(780, 380)
        root.geometry('910x480')
        wrap = ttk.Frame(root, padding=20)
        wrap.pack(fill='both', expand=True)
        top = ttk.Frame(wrap)
        top.pack(fill='x')
        ttk.Label(top, text='本机书库', font=('Microsoft YaHei UI', 16, 'bold')).pack(side='left')
        self.batch = ttk.Button(top, text='导出全部已下载书籍', command=self.save_all)
        self.batch.pack(side='right', padx=8)
        self.refresh = ttk.Button(top, text='刷新书库', command=self.reload)
        self.refresh.pack(side='right')
        self.listing = ttk.Treeview(wrap, columns=('title', 'author', 'status'), show='headings',
                                    selectmode='browse')
        for key, label, width in [('title', '书名', 315), ('author', '作者', 160), ('status', '状态', 280)]:
            self.listing.heading(key, text=label, anchor='w')
            self.listing.column(key, width=width)
        scroll = ttk.Scrollbar(wrap, command=self.listing.yview)
        self.listing.configure(yscrollcommand=scroll.set)
        bottom = ttk.Frame(wrap)
        bottom.pack(side='bottom', fill='x')
        self.output = Path('D:/微信读书导出/Windows') if Path('D:/').exists() else Path.home() / 'Downloads' / '微信读书导出'
        self.location = ttk.Label(bottom, text=str(self.output))
        self.location.pack(side='left')
        self.save = ttk.Button(bottom, text='导出 EPUB', command=self.save_book)
        self.save.pack(side='right')
        ttk.Button(bottom, text='打开目录', command=self.open_folder).pack(side='right', padx=8)
        self.choose = ttk.Button(bottom, text='更改目录', command=self.change_folder)
        self.choose.pack(side='right')
        self.note = ttk.Label(wrap, wraplength=740)
        self.note.pack(side='bottom', fill='x', pady=(0, 12))
        scroll.pack(side='right', fill='y', pady=14)
        self.listing.pack(fill='both', expand=True, pady=14)
        self.listing.bind('<<TreeviewSelect>>', self.selection)
        self.reload()

    def change_folder(self):
        folder = filedialog.askdirectory(initialdir=self.output)
        if folder:
            self.output = Path(folder)
            self.location.config(text=folder)

    def open_folder(self):
        self.output.mkdir(parents=True, exist_ok=True)
        os.startfile(self.output)

    def selection(self, event=None):
        ids = self.listing.selection()
        self.selected = self.books[int(ids[0])] if ids else None
        enabled = not self.busy and self.selected and not self.selected.issue
        self.save.config(state='normal' if enabled else 'disabled')

    def run(self, work, done):
        self.busy = True
        for btn in (self.save, self.choose, self.refresh, self.batch):
            btn.config(state='disabled')
        future = self.pool.submit(work)

        def finish():
            if not future.done():
                self.root.after(100, finish)
                return
            self.busy = False
            self.choose.config(state='normal')
            self.refresh.config(state='normal')
            try:
                done(future.result())
            except Exception as exc:
                self.note.config(text='操作失败，请检查微信读书下载状态和输出目录。')
                messagebox.showerror('操作失败', str(exc))
            self.batch.config(state='normal' if any(not b.issue for b in self.books) else 'disabled')
            self.selection()

        self.root.after(100, finish)

    def reload(self):
        self.note.config(text='正在只读扫描应用宝微信读书…')
        self.listing.delete(*self.listing.get_children())
        self.books = []
        self.run(scan, self.show_books)

    def show_books(self, books):
        self.books = books
        for i, book in enumerate(books):
            status = book.issue or f'可导出 · {len(book.chapters)} 章'
            self.listing.insert('', 'end', iid=str(i), values=(book.title, book.author, status))
        if books:
            self.listing.selection_set('0')
        count = sum(not b.issue for b in books)
        self.note.config(text=f'共 {len(books)} 本，{count} 本可导出。下载后请刷新。导出时会联网获取正文引用的微信读书配图。')

    def save_all(self):
        books, output = self.books, self.output
        self.note.config(text='正在批量导出，请稍候…')

        def report(result):
            saved, errors = result
            skipped = sum(bool(book.issue) for book in books)
            self.note.config(text=f'已导出 {len(saved)} 本，跳过 {skipped} 本，失败 {len(errors)} 本。')
            if errors:
                messagebox.showwarning('以下书籍导出失败', '\n'.join(errors))

        self.run(lambda: export_all(books, output), report)

    def save_book(self):
        book = self.selected
        output = self.output
        self.note.config(text='正在打包《' + book.title + '》，请稍候…')
        self.run(lambda: export(book, output), lambda path: self.note.config(text='已保存到 ' + str(path)))


if __name__ == '__main__':
    root = tk.Tk()
    App(root)
    root.mainloop()
