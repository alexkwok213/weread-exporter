"""Exercise the real Tk interface with the same 300-book scenario as the Mac UI."""
from dataclasses import asdict
from pathlib import Path
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from win_desktop import App
from win_menu import MenuBar
from win_model import Model
from win_widgets import ChoiceMenu, configure_theme
from windows_model import fixture


class InterfaceTest(unittest.TestCase):
    def test_clicking_the_open_choice_button_closes_its_menu(self):
        root = tk.Tk()
        try:
            root.geometry('380x230')
            menu = ChoiceMenu(root, lambda px: px)
            triggers = []
            selected = []
            for label in ('排序', '同时导出'):
                button = ttk.Button(root, text=label)
                button.configure(command=lambda button=button: menu.open(
                    button, ('一', '二'), 0, selected.append))
                button.pack()
                triggers.append(button)
            outside = ttk.Button(root, text='其他操作')
            outside.pack(side='bottom')
            root.update()
            root.focus_force()
            root.update()

            def click(button):
                button.event_generate('<Button-1>', x=10, y=10)
                root.update()
                button.event_generate('<ButtonRelease-1>', x=10, y=10)
                root.update()

            for button in triggers:
                with self.subTest(button=button.cget('text')):
                    click(button)
                    self.assertIs(menu.button, button)
                    click(button)
                    self.assertIsNone(menu.button)
                    self.assertFalse(menu.panel.winfo_ismapped())

            click(triggers[0])
            click(triggers[1])
            self.assertIs(menu.button, triggers[1])
            click(outside)
            self.assertIsNone(menu.button)

            click(triggers[0])
            menu.options.event_generate('<ButtonRelease-1>', x=-2, y=menu.options.winfo_height())
            root.update()
            self.assertIsNone(menu.button)
            self.assertEqual(selected, [])

            click(triggers[0])
            _, top, _, height = menu.options.bbox(1)
            menu.options.event_generate('<ButtonRelease-1>', x=5, y=top+height//2)
            root.update()
            self.assertEqual(selected, [1])
            self.assertIsNone(menu.button)
        finally:
            root.destroy()

    def test_titlebar_popup_releases_trigger_and_skips_disabled_commands(self):
        root = tk.Tk()
        try:
            root.geometry('420x280')
            assets = configure_theme(root, round)
            titlebar = ttk.Frame(root)
            titlebar.pack(fill='x')
            bar = MenuBar(root, titlebar, round)
            invoked = []
            menu = bar.menus['文件']
            menu.add_command(label='禁用', state='disabled', command=lambda: invoked.append('disabled'))
            menu.add_command(label='刷新', command=lambda: invoked.append('refresh'))
            button = bar.buttons[0]
            root.update()
            root.focus_force()
            root.update()

            bar.post(0)
            root.update()
            button.state(('active',))
            with patch.object(root, 'winfo_pointerxy', return_value=(-10000, -10000)):
                bar.toggle(0)
            self.assertFalse(button.instate(('active',)))
            # ttk can enter the trigger with the mouse still held when the grab ends.
            button.state(('pressed',))
            button.event_generate('<ButtonRelease-1>', x=10, y=10)
            root.update()
            self.assertIsNone(bar.current)
            self.assertFalse(bar.popup.winfo_ismapped())

            button.focus_set()
            bar.post(0, keyboard=True)
            root.update()
            self.assertEqual(bar.active, 1)
            bar.canvas.event_generate('<Return>')
            root.update()
            self.assertEqual(invoked, ['refresh'])
            self.assertIsNone(bar.current)
            self.assertEqual(root.focus_get(), button)
        finally:
            root.destroy()

    def test_search_filters_row_actions_progress_and_stopping_with_300_books(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp).resolve()
            books = [fixture(n) for n in range(1, 301)]
            gate = threading.Event()

            def export(book, folder):
                gate.wait(5)
                path = folder / (book.id.split(':')[-1] + '.epub')
                path.write_bytes(b'test export')
                return path

            model = Model(output / 'state.json', scanner=lambda: books, exporter=export)
            model.output, model.auto = output, False
            for n, book in enumerate(books, 1):
                if n % 4 == 2:
                    path = output / f'{n}.epub'
                    path.write_bytes(b'old export')
                    model.destination['exports'][book.id] = dict(asdict(book), epub=str(path))
                if n % 4 == 3:
                    model.failures[book.id] = {'fingerprint': book.fingerprint, 'message': '测试失败详情'}
            root = tk.Tk()
            root.withdraw()
            try:
                app = App(root, model)
                menu_buttons = app.menu_bar.buttons
                self.assertEqual([button.cget('text') for button in menu_buttons],
                                 ['文件', '编辑', '视图', '帮助'])
                self.assertEqual(str(root.cget('menu')), '')
                self.assertNotEqual(app.window_frame.window, root.winfo_id())
                file_menu = app.menus['文件']
                view_menu = app.menus['视图']
                self.assertEqual(app.menus['帮助'].entrycget(1, 'label'), '检查更新')
                app.refresh_books()
                model.scanning.result(timeout=3)
                model.tick()
                start = time.perf_counter()
                app.render()
                print(f'300-book interface rendered in {time.perf_counter()-start:.2f}s')
                style = ttk.Style(root)
                toolbar = (app.refresh, app.batch, app.sort_button, app.auto_button, app.limit_button)
                styles = {str(button.cget('style')) or 'TButton' for button in toolbar}
                self.assertEqual(len({style.lookup(name, 'font') for name in styles}), 1)
                for name in styles:
                    for state in ((), ('disabled',), ('selected',), ('focus',)):
                        self.assertEqual(style.lookup(name, 'foreground', state), '#000000')
                self.assertEqual(len(app.visible), 300)
                self.assertLess(len(app.row_slots), 20)
                self.assertIn(app.visible[0].id, app.row_widgets)
                pressed = app.row_widgets[app.visible[0].id][-1]
                pressed.state(('pressed',))
                app.canvas.yview_moveto(1.0)
                app.update_rows()
                self.assertFalse(pressed.instate(('pressed',)))
                self.assertIn(app.visible[-1].id, app.row_widgets)
                self.assertNotIn(app.visible[0].id, app.row_widgets)
                app.search_var.set('测试书籍')
                self.assertEqual(app.canvas.yview()[0], 0.0)
                app.canvas.yview_moveto(1.0)
                self.assertEqual(app.tabs['已导出'].cget('text'), '已导出  75')
                app.tabs['导出失败'].invoke()
                self.assertEqual(app.canvas.yview()[0], 0.0)
                self.assertEqual(len(app.visible), 75)
                app.search_var.set('003 作者 3')
                self.assertEqual(len(app.visible), 1)
                book = app.visible[0]
                self.assertEqual(app.row_widgets[book.id][-1].cget('text'), '重试')
                app.select(book)
                self.assertIn('测试失败详情', app.detail.cget('text'))
                app.search_var.set('没有这本书')
                self.assertIsNotNone(app.empty)
                root.tk.call(file_menu.cget('postcommand'))
                self.assertEqual(file_menu.entrycget('导出当前列表', 'state'), 'disabled')
                view_menu.invoke('已导出')
                self.assertEqual(app.filter_var.get(), '已导出')
                app.search_var.set('')
                self.assertEqual(len(app.visible), 75)
                self.assertEqual(app.row_widgets[app.visible[0].id][-1].cget('text'), '查看文件')
                app.filter_var.set('待导出')
                self.assertIn('关闭', app.auto_button.cget('text'))
                app.auto_button.invoke()
                self.assertIn('开启', app.auto_button.cget('text'))
                self.assertTrue(model.auto)
                app.auto_button.invoke()
                self.assertIn('关闭', app.auto_button.cget('text'))
                app.limit_button.invoke()
                self.assertEqual(app.choices.options.size(), 8)
                self.assertTrue(app.choices.options.get(model.limit-1).lstrip().startswith('✓'))
                app.choices.highlight(4)
                app.choices.accept()
                self.assertIsNone(app.choices.button)
                self.assertIn('5 本', app.limit_button.cget('text'))
                reopened = Model(model.state_path)
                try:
                    self.assertFalse(reopened.auto)
                    self.assertEqual(reopened.limit, 5)
                finally:
                    reopened.close()
                app.sort_button.invoke()
                self.assertEqual(app.choices.options.size(), 2)
                app.choices.highlight(1)
                app.choices.accept()
                self.assertEqual(app.sort_button.cget('text'), '书名排序')
                self.assertEqual(app.sort_var.get(), '书名排序')
                app.export_list()
                self.assertEqual(len(model.active), 5)
                self.assertEqual(model.total, 75)
                self.assertEqual(app.progress_row.winfo_manager(), 'pack')
                app.stop_batch()
                gate.set()
                deadline = time.monotonic() + 5
                while model.busy:
                    model.tick()
                    if time.monotonic() > deadline:
                        self.fail('UI export queue did not drain')
                    time.sleep(0.001)
                app.render()
                self.assertEqual(model.completed, 5)
                self.assertFalse(app.progress_row.winfo_manager())
                self.assertIn('已停止排队', app.message.cget('text'))
            finally:
                gate.set()
                model.pool.shutdown(wait=True)
                for timer in root.tk.splitlist(root.tk.call('after', 'info')):
                    root.tk.call('after', 'cancel', timer)
                root.destroy()
