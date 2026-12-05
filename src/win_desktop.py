"""Native Windows interface matching the Mac exporter's layout and operations."""
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import subprocess
import sys
from threading import Thread
import tkinter as tk
from tkinter import filedialog, font, ttk
import webbrowser

from win_frame import WindowFrame
from win_library import find_disk
from win_menu import MenuBar
from win_model import Model, FILTERS, SORTS
from win_state import BusyError, state_path, writer_session
from win_updates import RELEASES_URL, VERSION, latest_windows_release, version_number
from win_widgets import (BG, MUTED, SIDE, BLUE, INK, FONT, LINE, HOVER, ROW_ALT, SELECTED, BUTTON_FONT, BUTTON_INK,
                         ChoiceMenu, FittedLabel, configure_theme)

COLORS = {'待导出': '#147ad6', '已导出': '#21844a', '导出失败': '#c33c37',
          '未就绪': MUTED, '正在导出…': '#147ad6'}


class App:
    def __init__(self, root, model=None):
        self.root, self.model = root, model or Model()
        self.selected = None
        self.revision = -1
        self.visible = []
        self.row_widgets = {}
        self.row_slots = []
        self.row_update = None
        self.viewport = None
        self.first_row = 0
        self.dpi_scale = root.winfo_fpixels('1i') / 96
        self.row_fonts = [font.Font(root=root, font=(FONT, size)) for size in (10, 9)]
        self.row_height = sum(f.metrics('linespace') for f in self.row_fonts) + self.px(26)
        self.empty = None
        root.title('微信读书导出助手')
        width = min(self.px(1060), root.winfo_screenwidth() - self.px(48))
        height = min(self.px(700), root.winfo_screenheight() - self.px(96))
        root.geometry(f'{width}x{height}')
        root.minsize(min(self.px(860), width), min(self.px(560), height))
        root.configure(bg=BG)
        self.tiles = configure_theme(root, self.px)
        self.choices = ChoiceMenu(root, self.px)
        self.update_results = SimpleQueue()
        self.checking_updates = False
        self.update_notice = None
        self.about_dialog = None
        self.titlebar = tk.Frame(root, bg=SIDE, height=self.px(32))
        self.titlebar.pack(side='top', fill='x')
        self.titlebar.pack_propagate(False)
        side = tk.Frame(root, bg=SIDE, width=self.px(188))
        side.pack(side='left', fill='y')
        side.pack_propagate(False)
        tk.Label(side, text='微信读书', font=(FONT, 15, 'bold'), bg=SIDE, fg=INK).pack(
            anchor='w', padx=20, pady=(24, 0))
        self.summary = tk.Label(side, bg=SIDE, fg=MUTED, font=(FONT, 9))
        self.summary.pack(anchor='w', padx=20, pady=(3, 26))
        tk.Label(side, text='书库', bg=SIDE, fg=MUTED, font=(FONT, 9, 'bold')).pack(anchor='w', padx=20, pady=6)
        self.filter_var = tk.StringVar(value='全部')
        self.tabs = {}
        for category in FILTERS:
            btn = ttk.Radiobutton(side, variable=self.filter_var, value=category,
                                  style='Nav.TRadiobutton', command=lambda: self.render(reset_scroll=True), cursor='hand2')
            btn.pack(fill='x', padx=10, pady=2)
            self.tabs[category] = btn
        self.wrap = ttk.Frame(root, padding=(24, 20, 24, 14))
        self.wrap.pack(fill='both', expand=True)
        toolbar = ttk.Frame(self.wrap)
        toolbar.pack(fill='x', pady=(0, self.px(14)))
        gap = self.px(8)
        toolbar.columnconfigure(0, weight=1)
        for column in (1, 2, 3):
            toolbar.columnconfigure(column, uniform='action', minsize=self.px(144) + gap)
        for row in (0, 2):
            toolbar.rowconfigure(row, uniform='action', minsize=self.px(30))
        toolbar.rowconfigure(1, minsize=self.px(12))

        title = ttk.Frame(toolbar)
        title.grid(row=0, column=0, columnspan=2, sticky='w')
        self.heading = ttk.Label(title, font=(FONT, 18, 'bold'))
        self.heading.pack(side='left')
        self.count = ttk.Label(title, style='Muted.TLabel')
        self.count.pack(side='left', padx=10, pady=(8, 0))
        self.refresh = ttk.Button(toolbar, text='刷新书籍', command=self.refresh_books)
        self.batch = ttk.Button(toolbar, command=self.export_list, style='Primary.TButton')
        self.refresh.grid(row=0, column=2, sticky='nsew', padx=(gap, 0))
        self.batch.grid(row=0, column=3, sticky='nsew', padx=(gap, 0))

        field = ttk.Frame(toolbar, style='Search.TFrame', padding=(self.px(9), self.px(4)))
        field.grid(row=2, column=0, sticky='nsew')
        glass = tk.Label(field, text='\ue721', font=('Segoe MDL2 Assets', 11), bg=SIDE, fg=MUTED)
        glass.pack(side='left')
        self.search_var = tk.StringVar()
        entry = tk.Entry(field, textvariable=self.search_var, bg=SIDE, fg=INK, relief='flat', font=(FONT, 10), width=1)
        entry.pack(side='left', fill='x', expand=True, padx=(self.px(6), self.px(24)))
        hint = tk.Label(entry, text='搜索书名或作者', bg=SIDE, fg=MUTED, font=(FONT, 9), cursor='xterm')
        for widget in (hint, glass, field):
            widget.bind('<Button-1>', lambda e: entry.focus_set())
        clear = tk.Button(field, text='×', command=lambda: self.search_var.set(''), relief='flat',
                          bg=SIDE, fg=BUTTON_INK, font=BUTTON_FONT, activebackground=HOVER, activeforeground=BUTTON_INK,
                          bd=0, padx=4, pady=0, highlightthickness=0, cursor='hand2', takefocus=False)

        def search_changed(*_):
            if self.search_var.get():
                hint.place_forget()
                clear.place(relx=1, x=-self.px(7), rely=.5, anchor='e',
                            width=self.px(22), height=self.px(22))
            else:
                clear.place_forget()
                if root.focus_get() != entry:
                    hint.place(x=2, rely=.5, anchor='w')
            self.render(reset_scroll=True)

        hint.place(x=2, rely=.5, anchor='w')

        def search_focus(active):
            field.state(('focus',) if active else ('!focus',))
            if active:
                hint.place_forget()
            elif not self.search_var.get():
                hint.place(x=2, rely=.5, anchor='w')

        entry.bind('<FocusIn>', lambda e: search_focus(True))
        entry.bind('<FocusOut>', lambda e: search_focus(False))
        root.bind('<Control-f>', lambda e: entry.focus_set())
        entry.bind('<Escape>', lambda e: self.search_var.set(''))
        self.search_var.trace_add('write', search_changed)
        self.sort_var = tk.StringVar(value=SORTS[0])
        self.sort_button = ttk.Button(toolbar, text=self.sort_var.get(), style='Choice.TButton',
                                      command=self.choose_sort, cursor='hand2')
        self.auto_var = tk.BooleanVar(value=self.model.auto)
        self.auto_button = ttk.Checkbutton(toolbar, variable=self.auto_var, style='TButton',
                                           command=self.auto_changed, cursor='hand2')
        self.update_auto_label()
        self.limit_var = tk.IntVar(value=self.model.limit)
        self.limit_button = ttk.Button(toolbar, style='Choice.TButton',
                                       command=self.choose_limit, cursor='hand2')
        self.update_limit_label()
        for column, button in enumerate((self.sort_button, self.auto_button, self.limit_button), 1):
            button.grid(row=2, column=column, sticky='nsew', padx=(gap, 0))

        def open_choice(event):
            event.widget.invoke()
            return 'break'

        for trigger in (self.sort_button, self.limit_button):
            trigger.bind('<Down>', open_choice)
            trigger.bind('<Return>', open_choice)
        table = tk.Frame(self.wrap, bg=BG)
        table.pack(fill='both', expand=True)
        header = tk.Frame(table, bg=BG, padx=10, pady=6)
        table.columnconfigure(0, weight=1)
        table.columnconfigure(1, minsize=self.px(10))
        table.rowconfigure(2, weight=1)
        header.grid(row=0, column=0, sticky='ew')
        self.columns(header)
        for i, label in enumerate(('书名与作者', '导出状态', '操作')):
            tk.Label(header, text=label, anchor='center' if i == 2 else 'w', bg=BG, fg=MUTED,
                     font=(FONT, 9), width=1).grid(row=0, column=i, sticky='ew')
        tk.Frame(table, bg=LINE, height=self.px(1)).grid(row=1, column=0, columnspan=2, sticky='ew')
        self.canvas = tk.Canvas(table, highlightthickness=0, bg=BG, height=200)
        self.scrollbar = ttk.Scrollbar(table, orient='vertical', command=self.canvas.yview)
        self.scrollbar.grid(row=2, column=1, sticky='ns', padx=(self.px(2), 0))
        self.canvas.configure(yscrollcommand=self.scroll_changed)
        self.canvas.grid(row=2, column=0, sticky='nsew')
        self.rows = tk.Frame(self.canvas, bg='white')
        self.window = self.canvas.create_window(0, 0, window=self.rows, anchor='nw')
        self.canvas.bind('<Configure>', self.queue_rows)
        self.canvas.bind('<MouseWheel>', self.wheel)
        self.canvas.configure(takefocus=True)
        self.canvas.bind('<Up>', lambda e: self.move_selection(-1))
        self.canvas.bind('<Down>', lambda e: self.move_selection(1))
        self.canvas.bind('<Return>', lambda e: self.row_action(self.selected_book()))
        tk.Frame(self.wrap, bg=LINE, height=self.px(1)).pack(fill='x', pady=self.px(9))
        self.detail = ttk.Label(self.wrap, style='Muted.TLabel', wraplength=880)

        self.progress_row = ttk.Frame(self.wrap)
        self.progress = ttk.Progressbar(self.progress_row, length=self.px(140), mode='determinate')
        self.progress.pack(side='left')
        self.progress_text = ttk.Label(self.progress_row, style='Muted.TLabel')
        self.progress_text.pack(side='left', padx=10)
        ttk.Button(self.progress_row, text='停止排队', command=self.stop_batch).pack(side='right')
        self.message = ttk.Label(self.wrap, wraplength=880)
        self.message.pack(fill='x', pady=3)
        self.error_row = ttk.Frame(self.wrap, style='Error.TFrame', padding=self.px(8))
        self.error_actions = ttk.Frame(self.error_row, style='Error.TFrame')
        self.error_actions.pack(side='right', padx=(self.px(8), 0))
        self.error_action = ttk.Button(self.error_actions, command=self.handle_error, style='Alert.TButton')
        self.show_app = ttk.Button(self.error_actions, text='显示此应用', style='Alert.TButton', command=lambda:
                                   subprocess.Popen(['explorer.exe', '/select,', sys.executable if getattr(sys, 'frozen', False) else str(Path(__file__).resolve())]))
        self.error = ttk.Label(self.error_row, style='Error.TLabel', wraplength=680)
        self.error.pack(side='left', fill='x', expand=True)
        self.error_actions.bind('<Configure>', lambda e: self.resize_error(self.wrap.winfo_width()))
        bottom = ttk.Frame(self.wrap)
        bottom.pack(fill='x', pady=(8, 0))
        self.location = FittedLabel(bottom, self.row_fonts[1], bg=BG, fg=MUTED)
        self.location.pack(side='left', fill='x', expand=True, padx=(0, self.px(8)))
        ttk.Button(bottom, text='打开文件夹', command=self.open_folder).pack(side='right')
        self.choose = ttk.Button(bottom, text='更改', command=self.change_folder)
        self.choose.pack(side='right', padx=8)
        self.last_checked = ttk.Label(self.wrap, style='Muted.TLabel')
        self.last_checked.pack(anchor='w', pady=(5, 0))
        self.install_menubar(entry)
        self.wrap.bind('<Configure>', self.resize)
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.render()
        root.after(150, self.refresh_books)
        root.after(100, self.poll)
        root.after(15000, self.auto_refresh)

    def px(self, pixels):
        return round(pixels * self.dpi_scale)

    def columns(self, frame):
        for index, (minimum, weight) in enumerate(((200, 4), (165, 1), (94, 0))):
            frame.columnconfigure(index, minsize=self.px(minimum), weight=weight)

    def resize(self, event):
        if event.widget == self.wrap:
            self.detail.configure(wraplength=max(400, event.width-40))
            self.message.configure(wraplength=max(400, event.width-40))
            self.resize_error(event.width)

    def resize_error(self, width):
        self.error.configure(wraplength=max(self.px(120),
                                            width-self.error_actions.winfo_reqwidth()-self.px(76)))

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
            index = min(len(self.visible)-1, max(0, index+step))
            top = self.canvas.canvasy(0)
            bottom = top + self.canvas.winfo_height()
            if not (top <= index*self.row_height and (index+1)*self.row_height <= bottom):
                page = max(1, self.canvas.winfo_height() // self.row_height)
                self.canvas.yview_moveto(max(0, index if index*self.row_height < top else index-page+1)
                                         / len(self.visible))
            self.select(self.visible[index])

    def render(self, *, reset_scroll=False):
        m = self.model
        old_scroll = 0 if reset_scroll else self.canvas.yview()[0]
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
        self.heading.config(text='全部书籍' if self.filter_var.get() == '全部' else self.filter_var.get())
        self.count.config(text=f'{len(self.visible)} 本')
        self.canvas.configure(scrollregion=(0, 0, 0, len(self.visible)*self.row_height))
        self.canvas.yview_moveto(old_scroll)
        self.paint_rows()
        selected = self.selected_book()
        self.detail.config(text=f'《{selected.title}》  {m.detail(selected)}' if selected else '',
                           foreground=COLORS['导出失败'] if selected and selected.id in m.failures else MUTED)
        self.detail.pack_forget()
        if selected:
            self.detail.pack(fill='x', before=self.message, pady=(0, 5))
        self.message.config(text=m.message)
        self.error.config(text=m.error)
        self.error_action.config(text='查看缓存位置' if m.permission_needed else '查看失败')
        self.error_row.pack_forget()
        if m.error:
            self.error_row.pack(fill='x', before=self.location.master, pady=3)
        self.error_action.pack_forget()
        self.show_app.pack_forget()
        if m.error and (m.permission_needed or m.failures):
            self.error_action.pack(side='right')
            if m.permission_needed:
                self.show_app.pack(side='right', padx=(0, self.px(8)))
        if m.error:
            self.resize_error(self.wrap.winfo_width())
        self.progress_row.pack_forget()
        if m.batch_running:
            self.progress_row.pack(fill='x', before=self.message, pady=(0, 6))
            self.progress.config(maximum=max(1, m.total), value=m.completed)
            self.progress_text.config(text=f'已完成 {m.completed}/{m.total} · 同时导出 {len(m.active)} 本')
        self.location.set_text('导出位置  ' + str(m.output))
        self.last_checked.config(text='上次检查  ' + m.last_checked if m.last_checked else '')
        self.revision = m.revision

    def scroll_changed(self, first, last):
        self.scrollbar.set(first, last)
        if float(first) <= 0 and float(last) >= 1:
            self.scrollbar.grid_remove()
        else:
            self.scrollbar.grid()
        self.queue_rows()

    def queue_rows(self, event=None):
        if self.row_update is None:
            self.row_update = self.root.after_idle(self.update_rows)

    def update_rows(self):
        self.row_update = None
        viewport = (self.canvas.winfo_width(), self.canvas.winfo_height(), self.canvas.canvasy(0))
        if viewport != self.viewport:
            self.paint_rows()

    def make_row(self, slot):
        row = tk.Frame(self.rows, padx=10, pady=self.px(8))
        self.columns(row)
        labels = []
        for col, color in enumerate((INK, MUTED)):
            label = FittedLabel(row, self.row_fonts[col], fg=color)
            label.grid(row=col, column=0, sticky='ew', padx=(0, 18))
            labels.append(label)
        status = tk.Frame(row)
        status.grid(row=0, rowspan=2, column=1, sticky='ew', padx=(0, 8))
        primary = tk.Label(status, anchor='w', font=(FONT, 9))
        primary.pack(fill='x')
        secondary = tk.Label(status, anchor='w', fg=MUTED, font=(FONT, 8))
        secondary.pack(fill='x')
        button = ttk.Button(row, width=8, command=lambda: self.row_action(self.visible[self.first_row + slot]))
        button.grid(row=0, rowspan=2, column=2)
        for widget in [row, status, primary, secondary] + labels:
            widget.bind('<Button-1>', lambda e: self.select(self.visible[self.first_row + slot]))
        for widget in [row, status, primary, secondary, button] + labels:
            widget.bind('<MouseWheel>', self.wheel)
        return row, labels, status, primary, secondary, button

    def paint_rows(self):
        width, height, top = self.canvas.winfo_width(), self.canvas.winfo_height(), self.canvas.canvasy(0)
        self.viewport = width, height, top
        stride = self.row_height
        self.first_row = max(0, int(top // stride))
        stop = max(self.first_row + 1, int((top + height) // stride) + 1)
        shown = self.visible[self.first_row:stop]
        self.canvas.coords(self.window, 0, self.first_row*stride)
        content_height = len(shown)*stride if self.visible else height
        self.canvas.itemconfigure(self.window, width=width, height=max(1, content_height))
        if not shown:
            if self.empty is None:
                self.empty = tk.Label(self.rows, bg=BG, fg=MUTED, font=(FONT, 12))
                self.empty.pack(fill='both', expand=True)
            if self.visible:
                self.empty.config(text='')
            elif self.model.permission_needed:
                self.empty.config(text='暂时无法读取微信读书缓存')
            elif self.model.scanning is not None or not self.model.last_checked and not self.model.books:
                self.empty.config(text='正在读取本机下载…' if not self.model.error else '暂时无法读取本机下载')
            elif not self.model.books:
                self.empty.config(text='先在微信读书中下载电子书')
            else:
                self.empty.config(text='没有匹配的书籍' if self.search_var.get() else '此分类暂无书籍')
        elif self.empty is not None:
            self.empty.destroy()
            self.empty = None
        while len(self.row_slots) < len(shown):
            self.row_slots.append(self.make_row(len(self.row_slots)))
        previous_books = {widgets[-1]: identity for identity, widgets in self.row_widgets.items()}
        for row, *_, button in self.row_slots[len(shown):]:
            button.state(('!pressed',))
            row.place_forget()
        self.row_widgets.clear()
        m = self.model
        blocked = m.busy or m.batch_running
        for slot, book in enumerate(shown):
            index = self.first_row + slot
            row, labels, status, primary, secondary, button = self.row_slots[slot]
            self.row_widgets[book.id] = self.row_slots[slot]
            if previous_books.get(button) != book.id:
                # A press started on a different book must not activate a recycled row.
                button.state(('!pressed',))
            row.place(y=slot*stride, relwidth=1, height=stride)
            bg = SELECTED if book.id == self.selected else (BG if index % 2 == 0 else ROW_ALT)
            for widget in [row, status, primary, secondary] + labels:
                widget.config(bg=bg)
            for label, value in zip(labels, (book.title, book.author)):
                label.set_text(value)
            state = m.status(book)
            primary.config(text='●  ' + state, fg=COLORS[state])
            secondary.config(text=f'{book.downloaded}/{book.expected} 个正文文件' if book.source_cached
                             else '缓存已移除 · EPUB 已保留')
            action = '查看文件' if book.exported else ('重试' if book.id in m.failures else '导出')
            style = {SELECTED: 'Selected.TButton', ROW_ALT: 'Alternate.TButton'}.get(bg, 'TButton')
            button.config(text=action, style=style,
                          state='normal' if book.exported or (book.ready and not blocked) else 'disabled')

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

    def update_auto_label(self):
        state = '开启' if self.auto_var.get() else '关闭'
        self.auto_button.config(text=f'自动导出 · {state}')

    def auto_changed(self):
        self.model.set_auto(self.auto_var.get())
        self.update_auto_label()

    def choose_sort(self):
        self.choices.open(self.sort_button, SORTS, SORTS.index(self.sort_var.get()), self.sort_changed)

    def sort_changed(self, index):
        self.sort_var.set(SORTS[index])
        self.sort_button.config(text=SORTS[index])
        self.render(reset_scroll=True)

    def choose_limit(self):
        choices = [f'{count} 本' for count in range(1, 9)]
        self.choices.open(self.limit_button, choices, self.limit_var.get()-1, self.limit_changed)

    def update_limit_label(self):
        self.limit_button.config(text=f'同时导出 · {self.limit_var.get()} 本')

    def limit_changed(self, index):
        self.model.set_limit(index+1)
        self.limit_var.set(self.model.limit)
        self.update_limit_label()
        self.render()

    def install_menubar(self, search_entry):
        self.menu_bar = MenuBar(self.root, self.titlebar, self.px)
        self.menus = self.menu_bar.menus
        file_menu = self.menus['文件']
        file_actions = (('刷新书籍', self.refresh), ('导出当前列表', self.batch),
                        ('更改导出位置', self.choose))
        for label, button in file_actions:
            if button == self.choose:
                file_menu.add_separator()
            file_menu.add_command(label=label, command=button.invoke)
        file_menu.add_command(label='打开导出文件夹', command=self.open_folder)
        file_menu.add_separator()
        file_menu.add_command(label='退出', command=self.close)

        def prepare_file_menu():
            self.choices.dismiss()
            for label, button in file_actions:
                state = 'disabled' if button.instate(('disabled',)) else 'normal'
                file_menu.entryconfigure(label, state=state)

        file_menu.configure(postcommand=prepare_file_menu)
        edit_menu = self.menus['编辑']
        edit_menu.add_command(label='搜索书名或作者', accelerator='Ctrl+F', command=search_entry.focus_set)
        edit_menu.add_command(label='清除搜索', command=lambda: self.search_var.set(''))

        def prepare_edit_menu():
            self.choices.dismiss()
            edit_menu.entryconfigure('清除搜索', state='normal' if self.search_var.get() else 'disabled')

        edit_menu.configure(postcommand=prepare_edit_menu)
        view_menu = self.menus['视图']
        view_menu.configure(postcommand=self.choices.dismiss)
        for category in FILTERS:
            view_menu.add_radiobutton(label='全部书籍' if category == '全部' else category,
                                      variable=self.filter_var, value=category,
                                      command=lambda: self.render(reset_scroll=True))
        view_menu.add_separator()
        for index, sort in enumerate(SORTS):
            view_menu.add_radiobutton(label=sort, variable=self.sort_var, value=sort,
                                      command=lambda index=index: self.sort_changed(index))

        help_menu = self.menus['帮助']
        help_menu.configure(postcommand=self.choices.dismiss)
        help_menu.add_command(label='关于本应用', command=self.show_about)
        help_menu.add_command(label='检查更新', command=self.check_updates)
        help_menu.add_separator()
        help_menu.add_command(label='打开发布页', command=lambda: webbrowser.open(RELEASES_URL))

        controls = tk.Frame(self.titlebar, bg=SIDE, width=self.px(138))
        controls.pack(side='right', fill='y')
        controls.pack_propagate(False)

        def caption_button(glyph, command, close=False):
            button = tk.Button(controls, text=glyph, command=command, font=('Segoe MDL2 Assets', 10),
                               bg=SIDE, fg=BUTTON_INK, activebackground='#c42b1c' if close else HOVER,
                               activeforeground=BG if close else BUTTON_INK, relief='flat', overrelief='flat',
                               bd=0, padx=0, pady=0, highlightthickness=0, takefocus=False)
            button.pack(side='left', fill='both', expand=True)
            return button

        def minimize():
            self.window_frame.minimize()

        def toggle_maximize():
            self.window_frame.toggle_maximize()

        caption_button('\ue921', minimize)
        maximize = caption_button('\ue922', toggle_maximize)
        caption_button('\ue8bb', self.close)
        drag_area = tk.Frame(self.titlebar, bg=SIDE)
        drag_area.pack(side='left', fill='both', expand=True)
        self.window_frame = WindowFrame(self.root, drag_area, maximize)
        drag_area.bind('<ButtonPress-1>', self.window_frame.begin_drag)
        drag_area.bind('<Double-Button-1>', lambda e: self.window_frame.toggle_maximize())

        def sync_maximize(event):
            if event.widget == self.root:
                glyph = '\ue923' if self.window_frame.is_maximized() else '\ue922'
                if maximize.cget('text') != glyph:
                    maximize.configure(text=glyph)

        self.root.bind('<Configure>', sync_maximize, add='+')

    def info_dialog(self, title, text):
        dialog = tk.Toplevel(self.root)
        dialog.withdraw()
        dialog.title(title)
        dialog.transient(self.root)
        dialog.resizable(False, False)
        dialog.minsize(self.px(400), 0)
        panel = ttk.Frame(dialog, padding=self.px(20))
        panel.pack(fill='both', expand=True)
        ttk.Label(panel, text=title, font=(FONT, 14, 'bold')).pack(anchor='w')
        message = ttk.Label(panel, text=text, style='Muted.TLabel', width=42,
                            wraplength=self.px(360), justify='left')
        message.pack(fill='x', pady=(self.px(8), self.px(16)))
        actions = ttk.Frame(panel)
        actions.pack(fill='x')
        close = ttk.Button(actions, text='关闭', command=dialog.destroy, style='Primary.TButton')
        close.pack(side='right')
        dialog.bind('<Escape>', lambda e: dialog.destroy())
        dialog.update_idletasks()
        x = max(0, self.root.winfo_rootx() + (self.root.winfo_width()-dialog.winfo_reqwidth())//2)
        y = max(0, self.root.winfo_rooty() + (self.root.winfo_height()-dialog.winfo_reqheight())//2)
        dialog.geometry(f'+{x}+{y}')
        dialog.deiconify()
        close.focus_set()
        return dialog, message, actions

    def show_about(self):
        if self.about_dialog is not None and self.about_dialog.winfo_exists():
            self.about_dialog.lift()
            return
        self.about_dialog, _, actions = self.info_dialog('微信读书导出助手', f'Windows 版 · {VERSION}')
        ttk.Button(actions, text='打开发布页', command=lambda: webbrowser.open(RELEASES_URL)).pack(
            side='right', padx=(0, self.px(8)))

    def check_updates(self):
        if self.update_notice is not None and self.update_notice[0].winfo_exists():
            self.update_notice[0].lift()
            return
        self.update_notice = self.info_dialog('检查更新', f'当前版本 {VERSION}\n正在检查 Windows 发布版…')
        if not self.checking_updates:
            self.checking_updates = True
            Thread(target=self.load_release, daemon=True).start()

    def load_release(self):
        try:
            tag = latest_windows_release()
        except (OSError, ValueError):
            tag = None
        self.update_results.put(tag)

    def poll_updates(self):
        try:
            tag = self.update_results.get_nowait()
        except Empty:
            return
        self.checking_updates = False
        dialog, message, actions = self.update_notice
        if not dialog.winfo_exists():
            return
        if tag is None:
            text, url = '暂时无法检查更新。可以打开发布页手动查看。', RELEASES_URL
        else:
            latest = tag.removeprefix('v')
            newer = version_number(tag) > version_number(VERSION)
            status = '发现新版，可在发布页下载安装包。' if newer else '未发现更高版本。'
            text = f'最新 Windows 发布版 {latest}\n{status}'
            url = f'{RELEASES_URL}/tag/{tag}'
        message.configure(text=f'当前版本 {VERSION}\n{text}')
        ttk.Button(actions, text='打开发布页', command=lambda: webbrowser.open(url)).pack(
            side='right', padx=(0, self.px(8)))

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
        folder = filedialog.askdirectory(parent=self.root, initialdir=self.model.output)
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
        self.poll_updates()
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

def make_window():
    root = tk.Tk()
    root.title('微信读书导出助手')
    if sys.platform == 'win32':
        base = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
        root.iconbitmap(default=str(base / 'icons/windows.ico'))
    return root


def show_busy(error):
    root = make_window()
    scale = root.winfo_fpixels('1i') / 96

    def px(pixels):
        return round(pixels * scale)

    tiles = configure_theme(root, px)
    root.resizable(False, False)
    panel = ttk.Frame(root, padding=px(22))
    panel.pack(fill='both', expand=True)
    ttk.Label(panel, text='导出记录正在使用', font=(FONT, 14, 'bold')).pack(anchor='w')
    ttk.Label(panel, text=str(error), style='Muted.TLabel', wraplength=px(340),
              justify='left').pack(anchor='w', pady=(px(8), px(18)))
    close = ttk.Button(panel, text='确定', style='Primary.TButton', command=root.destroy)
    close.pack(anchor='e')
    close.focus_set()
    root.bind('<Return>', lambda e: root.destroy())
    root.bind('<Escape>', lambda e: root.destroy())
    root.mainloop()


def main():
    try:
        if sys.platform == 'win32':
            # Tk 8.6 uses the system DPI when creating its fonts and widgets.
            from ctypes import windll
            windll.user32.SetProcessDPIAware()
        with writer_session(state_path()):
            root = make_window()
            root.withdraw()
            App(root)
            root.deiconify()
            root.mainloop()
    except BusyError as exc:
        show_busy(exc)
        return 3
    return 0


if __name__ == '__main__':
    sys.exit(main())
