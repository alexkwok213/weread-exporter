"""Exercise the real Tk interface with the same 300-book scenario as the Mac UI."""
from ctypes import addressof, byref, windll
from ctypes import wintypes as win
from dataclasses import asdict
from pathlib import Path
import sys
import tempfile
import threading
import time
import tkinter as tk
from tkinter import ttk
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from win_desktop import App, main
from win_frame import WM_ERASEBKGND, WM_EXITSIZEMOVE, WM_SIZING, WindowFrame
from win_library import CacheNotFound, CatalogueUpdating
from win_menu import ChoiceMenu, MenuBar
from win_model import Model
from win_state import BusyError, writer_session
from win_widgets import configure_theme
from windows_model import fixture


def menu_text(canvas):
    return [canvas.itemcget(item, 'text') for item in canvas.find_all() if canvas.type(item) == 'text']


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
            outside_clicks = []
            outside = ttk.Button(root, text='其他操作', command=lambda: outside_clicks.append(True))
            outside.pack(side='bottom')
            footer = ttk.Button(root, text='导出格式')
            footer.configure(command=lambda: menu.open(footer, ('EPUB', 'Markdown（含配图）', 'TXT'),
                                                        0, selected.append))
            footer.pack(side='bottom')
            blank = tk.Frame(root)
            blank.pack(fill='both', expand=True)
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
                    self.assertFalse(menu.popup.winfo_ismapped())

            click(triggers[0])
            self.assertEqual(menu.popup.winfo_rooty(), triggers[0].winfo_rooty()+triggers[0].winfo_height()+4)
            self.assertEqual(menu.popup.winfo_height(), 2*menu.padding+2*menu.row_height)
            click(triggers[1])
            self.assertIs(menu.button, triggers[1])
            click(outside)
            self.assertIsNone(menu.button)
            self.assertEqual(outside_clicks, [True])

            triggers[0].focus_set()
            click(triggers[0])
            click(blank)
            self.assertIsNone(menu.button)
            self.assertNotEqual(root.focus_lastfor(), triggers[0])

            click(triggers[0])
            menu.canvas.event_generate('<ButtonRelease-1>', x=10, y=menu.padding-1)
            root.update()
            self.assertIsNone(menu.button)
            self.assertEqual(selected, [])

            click(triggers[0])
            second_row = menu.padding+menu.row_height*3//2
            menu.canvas.event_generate('<Motion>', x=20, y=second_row)
            root.update()
            self.assertEqual(menu.active, 1)
            self.assertEqual(menu_text(menu.canvas), ['✓', '一', '二'])
            menu.canvas.event_generate('<ButtonRelease-1>', x=20, y=second_row)
            root.update()
            self.assertEqual(selected, [1])
            self.assertIsNone(menu.button)

            click(triggers[0])
            self.assertEqual(root.focus_get(), menu.canvas)
            menu.canvas.event_generate('<Down>')
            root.update()
            self.assertEqual(menu.active, 1)
            menu.canvas.event_generate('<Escape>')
            root.update()
            self.assertIsNone(menu.button)
            self.assertEqual(root.focus_get(), triggers[0])
            self.assertEqual(selected, [1])

            click(footer)
            self.assertEqual(menu.popup.winfo_rooty()+menu.popup.winfo_height()+4, footer.winfo_rooty())
            self.assertEqual(menu_text(menu.canvas), ['✓', 'EPUB', 'Markdown（含配图）', 'TXT'])
            self.assertLess(menu.canvas.bbox('all')[2], menu.canvas.winfo_width())
            click(footer)
            self.assertFalse(menu.popup.winfo_ismapped())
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

    def test_window_resize_reflows_visible_titles_and_closes_open_menu(self):
        with tempfile.TemporaryDirectory() as temp:
            model = Model(Path(temp) / 'state.json', scanner=lambda: [])
            model.books = [fixture(n) for n in range(1, 30)]
            model.books[1].title += '（这是一本用于检查可见范围和书名截断的长书名）' * 5
            root = tk.Tk()
            root.withdraw()
            try:
                app = App(root, model)
                for job in root.tk.splitlist(root.tk.call('after', 'info')):
                    if root.tk.call('after', 'info', job)[-1] == 'timer':
                        root.after_cancel(job)
                minimum, height = root.minsize()
                wider = min(root.winfo_screenwidth()-app.px(8), minimum+app.px(200))
                root.geometry(f'{minimum}x{height}')
                root.deiconify()
                root.update()

                first = app.visible[0]
                row = app.row_widgets[first.id]
                narrow = app.canvas.itemcget(row.labels[0], 'text')
                self.assertTrue(narrow.endswith('…'))
                app.sort_button.invoke()
                self.assertIs(app.choices.button, app.sort_button)
                controls = (app.refresh, app.batch, app.sort_button, app.auto_button, app.limit_button)
                sizes = [(button.winfo_width(), button.winfo_height()) for button in controls]
                with patch.object(row, 'show', wraps=row.show) as repaint:
                    root.geometry(f'{wider}x{height}')
                    root.update()
                    repaint.assert_not_called()
                self.assertIs(app.row_widgets[first.id], row)
                self.assertIsNone(app.choices.button)
                self.assertGreater(len(app.canvas.itemcget(row.labels[0], 'text')), len(narrow))

                # The grid can finish moving its labels after the viewport's resize callback.
                app.header.columnconfigure(0, weight=1)
                app.header.columnconfigure(1, weight=4)
                root.update()
                self.assertEqual(app.canvas.coords(row.primary)[0], app.header.grid_bbox(1, 0)[0])
                action_left, _, action_width, _ = app.header.grid_bbox(2, 0)
                self.assertEqual(app.canvas.coords(row.action)[0], action_left+action_width//2)
                self.assertEqual([(button.winfo_width(), button.winfo_height()) for button in controls], sizes)

                app.canvas.event_generate('<Button-1>', x=20, y=app.row_height+app.row_height//2)
                root.update()
                self.assertEqual(app.selected, app.visible[1].id)
                self.assertIn(app.visible[1].title, app.detail.cget('text'))

                row.button.focus_force()
                root.update()
                self.assertEqual(root.focus_get(), row.button)
                app.canvas.yview_moveto(1)
                root.update()
                self.assertNotIn(first.id, app.row_widgets)
                self.assertEqual(root.focus_get(), app.canvas)
            finally:
                model.close()
                root.destroy()

    def test_custom_caption_keeps_system_window_commands(self):
        root = tk.Tk()
        root.withdraw()
        try:
            root.geometry('480x320+30+60')
            maximize = ttk.Button(root, text='最大化')
            maximize.pack(side='right', anchor='n')
            drag_area = ttk.Frame(root)
            drag_area.pack(fill='both', expand=True)
            frame = WindowFrame(root, drag_area, maximize)
            root.deiconify()
            root.update()

            get_style = windll.user32.GetWindowLongW
            get_style.argtypes = (win.HWND, win.INT)
            caption = 0x00C00000
            self.assertEqual(get_style(frame.window, -16) & caption, caption)
            outer = win.RECT()
            self.assertTrue(windll.user32.GetWindowRect(frame.window, byref(outer)))
            top = root.winfo_rooty()
            self.assertEqual(top-outer.top, outer.bottom-top-root.winfo_height())
            restored = root.geometry()

            frame.toggle_maximize()
            root.update()
            self.assertEqual(root.state(), 'zoomed')
            frame.toggle_maximize()
            root.update()
            self.assertEqual(root.state(), 'normal')
            self.assertEqual(root.geometry(), restored)

            frame.minimize()
            root.update()
            self.assertEqual(root.state(), 'iconic')
            root.deiconify()
            root.update()
            self.assertEqual(root.geometry(), restored)
        finally:
            root.destroy()

    def test_second_launch_restores_the_desktop_that_owns_the_writer_lock(self):
        with tempfile.TemporaryDirectory() as temp:
            desktop_state = Path(temp) / 'desktop.json'
            cli_state = Path(temp) / 'cli.json'
            root = tk.Tk()
            root.withdraw()
            try:
                frame = WindowFrame(root, tk.Frame(root), ttk.Button(root))

                def relaunch():
                    root.update()
                    frame.minimize()
                    root.update()
                    self.assertEqual(root.state(), 'iconic')
                    self.assertEqual(main(), 0)
                    root.update()
                    self.assertEqual(root.state(), 'normal')
                    with self.assertRaises(BusyError), writer_session(desktop_state):
                        self.fail('The original desktop must still own its writer lock')

                    # A different state file can be locked by a CLI with no desktop window.
                    with (writer_session(cli_state), patch('win_desktop.state_path', return_value=cli_state),
                          patch('win_frame.monotonic', side_effect=(0, 2))):
                        self.assertEqual(main(), 3)
                    busy.assert_called_once()

                with (patch('win_desktop.state_path', return_value=desktop_state),
                      patch('win_desktop.make_window', return_value=root) as make_window,
                      patch('win_desktop.App', return_value=Mock(window_frame=frame)),
                      patch('win_desktop.show_busy') as busy, patch.object(root, 'mainloop', side_effect=relaunch)):
                    self.assertEqual(main(), 0)
                    make_window.assert_called_once()
            finally:
                root.destroy()

    def test_native_frame_fills_exposed_pixels_on_both_layers(self):
        root = tk.Tk()
        root.withdraw()
        dc = bitmap = previous_bitmap = None
        user, gdi = windll.user32, windll.gdi32
        user.GetDC.argtypes, user.GetDC.restype = (win.HWND,), win.HDC
        user.ReleaseDC.argtypes = (win.HWND, win.HDC)
        user.SendMessageW.argtypes = (win.HWND, win.UINT, win.WPARAM, win.LPARAM)
        gdi.CreateCompatibleDC.argtypes, gdi.CreateCompatibleDC.restype = (win.HDC,), win.HDC
        gdi.CreateCompatibleBitmap.argtypes = (win.HDC, win.INT, win.INT)
        gdi.CreateCompatibleBitmap.restype = win.HBITMAP
        gdi.SelectObject.argtypes, gdi.SelectObject.restype = (win.HDC, win.HGDIOBJ), win.HGDIOBJ
        gdi.IntersectClipRect.argtypes = (win.HDC, win.INT, win.INT, win.INT, win.INT)
        gdi.SelectClipRgn.argtypes = (win.HDC, win.HRGN)
        gdi.PatBlt.argtypes = (win.HDC, win.INT, win.INT, win.INT, win.INT, win.DWORD)
        gdi.GetPixel.argtypes, gdi.GetPixel.restype = (win.HDC, win.INT, win.INT), win.COLORREF
        gdi.GetDCBrushColor.argtypes, gdi.GetDCBrushColor.restype = (win.HDC,), win.COLORREF
        gdi.DeleteObject.argtypes = (win.HGDIOBJ,)
        gdi.DeleteDC.argtypes = (win.HDC,)
        try:
            root.configure(background='#edf2fa')
            frame = WindowFrame(root, ttk.Frame(root), ttk.Button(root))
            root.deiconify()
            root.update()
            source = user.GetDC(frame.window)
            self.assertTrue(source)
            try:
                dc = gdi.CreateCompatibleDC(source)
                bitmap = gdi.CreateCompatibleBitmap(source, 8, 8)
                self.assertTrue(dc and bitmap)
            finally:
                user.ReleaseDC(frame.window, source)
            previous_bitmap = gdi.SelectObject(dc, bitmap)
            self.assertTrue(previous_bitmap)

            for window in (frame.window, root.winfo_id()):
                with self.subTest(window=window):
                    self.assertTrue(gdi.PatBlt(dc, 0, 0, 8, 8, 0x42))  # BLACKNESS
                    gdi.IntersectClipRect(dc, 2, 2, 6, 6)
                    old_color = gdi.GetDCBrushColor(dc)
                    self.assertEqual(user.SendMessageW(window, WM_ERASEBKGND, dc, 0), 1)
                    self.assertEqual(gdi.GetDCBrushColor(dc), old_color)
                    gdi.SelectClipRgn(dc, None)
                    self.assertEqual(gdi.GetPixel(dc, 2, 2), 0xFAF2ED)
                    self.assertEqual(gdi.GetPixel(dc, 0, 0), 0)
        finally:
            if previous_bitmap:
                gdi.SelectObject(dc, previous_bitmap)
            if bitmap:
                gdi.DeleteObject(bitmap)
            if dc:
                gdi.DeleteDC(dc)
            root.destroy()

    def test_live_resize_keeps_the_client_in_step_with_each_native_size(self):
        root = tk.Tk()
        root.withdraw()
        try:
            root.geometry('480x360+120+100')
            drag_area = ttk.Frame(root)
            drag_area.pack(fill='both', expand=True)
            maximize = ttk.Button(root, text='最大化')
            frame = WindowFrame(root, drag_area, maximize)
            root.deiconify()
            root.update()
            outer = win.RECT()
            user = windll.user32
            user.GetClientRect.argtypes = (win.HWND, win.LPRECT)
            send = user.SendMessageW
            send.argtypes = (win.HWND, win.UINT, win.WPARAM, win.LPARAM)
            self.assertTrue(user.GetWindowRect(frame.window, byref(outer)))

            # Mark a sizing loop without entering Tk's native modal loop in this test.
            frame.in_size_move = True
            for edge, dx1, dy1, dx2, dy2 in ((2, 0, 0, 30, 0), (6, 0, 0, 30, 26), (4, 18, 20, 30, 26)):
                with self.subTest(edge=edge):
                    left, top = outer.left+dx1, outer.top+dy1
                    right, bottom = outer.right+dx2, outer.bottom+dy2
                    proposed = win.RECT(left, top, right, bottom)
                    send(frame.window, WM_SIZING, edge, addressof(proposed))
                    self.assertTrue(user.SetWindowPos(frame.window, None, left, top, right-left, bottom-top, 0x14))
                    client = win.RECT()
                    self.assertTrue(user.GetClientRect(frame.window, byref(client)))
                    self.assertEqual((root.winfo_width(), root.winfo_height()), (client.right, client.bottom))
            self.assertTrue(frame.resizing)
            send(frame.window, WM_EXITSIZEMOVE, 0, 0)
            self.assertFalse(frame.in_size_move or frame.resizing)
        finally:
            root.destroy()

    def test_background_refresh_recovers_and_updates_books_with_auto_export_off(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            old, pending, ready = fixture(4), fixture(8), fixture(8)
            pending.issue = '缓存不完整'
            pending.downloaded = 0
            scanner = Mock(side_effect=[CatalogueUpdating('目录正在更新'), [old, pending], [old, ready]])
            exporter = Mock()
            model = Model(folder / 'state.json', scanner=scanner, exporter=exporter)
            model.output, model.auto = folder, False
            previous = folder / 'previous.epub'
            previous.write_bytes(b'previous export')
            old.set_export(previous)
            model.destination['exports'][old.id] = old.export_record()
            model.books = [old]
            root = tk.Tk()
            root.withdraw()
            try:
                app = App(root, model)
                app.refresh_books()
                self.assertIsInstance(model.scanning.exception(timeout=3), CatalogueUpdating)
                app.poll()
                self.assertEqual([book.id for book in app.visible], [old.id])
                self.assertIn('自动重试', app.message.cget('text'))
                self.assertFalse(app.error_row.winfo_manager())

                with patch.object(app.window_frame, 'resizing', True):
                    app.auto_refresh()
                    scanner.assert_called_once_with()
                app.auto_refresh()
                model.scanning.result(timeout=3)
                with patch.object(app.window_frame, 'in_size_move', True):
                    app.poll()
                    self.assertEqual(app.count.cget('text'), '1 本')
                app.poll()
                self.assertEqual(app.tabs['未就绪'].cget('text'), '未就绪  1')
                self.assertEqual(app.count.cget('text'), '2 本')

                app.auto_refresh()
                model.scanning.result(timeout=3)
                app.poll()
                self.assertEqual(app.tabs['未就绪'].cget('text'), '未就绪  0')
                self.assertEqual(app.tabs['待导出'].cget('text'), '待导出  1')
                self.assertEqual(app.visible[0].id, ready.id)
                self.assertIn('已识别 2 本书', app.message.cget('text'))
                exporter.assert_not_called()
            finally:
                model.pool.shutdown(wait=True)
                for job in root.tk.splitlist(root.tk.call('after', 'info')):
                    root.after_cancel(job)
                root.destroy()

    def test_missing_cache_offers_a_manual_file_and_can_return_to_auto_detection(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            disk = folder / 'Custom Cache' / 'data.vhd'
            book = fixture(4)
            scanner = Mock(side_effect=[CacheNotFound('未找到微信读书缓存'), [book], [book]])
            model = Model(folder / 'state.json', scanner=scanner)
            model.auto = False
            root = tk.Tk()
            root.withdraw()
            try:
                app = App(root, model)
                app.refresh_books()
                self.assertIsInstance(model.scanning.exception(timeout=3), CacheNotFound)
                app.poll()
                self.assertEqual(app.error_action.cget('text'), '选择缓存文件')
                self.assertTrue(app.error_action.winfo_manager())

                def choose_file(**_):
                    app.auto_refresh()
                    scanner.assert_called_once_with()
                    return str(disk)

                with patch('win_desktop.filedialog.askopenfilename', side_effect=choose_file), \
                        patch('win_model.find_disk', return_value=disk) as discover:
                    app.error_action.invoke()
                discover.assert_called_once_with(str(disk))
                model.scanning.result(timeout=3)
                app.poll()
                self.assertEqual(scanner.call_args.kwargs, {'cache_path': disk})
                self.assertEqual(app.count.cget('text'), '1 本')
                self.assertFalse(app.error_row.winfo_manager())
                reopened = Model(model.state_path)
                try:
                    self.assertEqual(reopened.cache_path, disk)
                finally:
                    reopened.close()

                with patch('win_desktop.filedialog.askopenfilename', return_value=str(folder / 'wrong.vhd')), \
                        patch('win_model.find_disk', side_effect=CacheNotFound('无法识别此文件')), \
                        patch.object(app, 'info_dialog') as dialog:
                    app.menus['文件'].invoke('选择缓存文件…')
                self.assertEqual(model.cache_path, disk)
                dialog.assert_called_once()

                app.menus['文件'].invoke('自动查找缓存')
                model.scanning.result(timeout=3)
                app.poll()
                self.assertIsNone(model.cache_path)
                self.assertNotIn('cache_path', model.state['settings'])
                self.assertEqual(scanner.call_args.kwargs, {})
            finally:
                model.pool.shutdown(wait=True)
                for job in root.tk.splitlist(root.tk.call('after', 'info')):
                    root.after_cancel(job)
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
                pressed = app.row_widgets[app.visible[0].id].button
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
                self.assertEqual(app.row_widgets[book.id].button.cget('text'), '重试')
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
                self.assertEqual(app.row_widgets[app.visible[0].id].button.cget('text'), '查看文件')
                app.filter_var.set('待导出')
                self.assertIn('关闭', app.auto_button.cget('text'))
                app.auto_button.invoke()
                self.assertIn('开启', app.auto_button.cget('text'))
                self.assertTrue(model.auto)
                app.auto_button.invoke()
                self.assertIn('关闭', app.auto_button.cget('text'))
                app.limit_button.invoke()
                labels = menu_text(app.choices.canvas)
                self.assertEqual(labels.index('✓'), model.limit-1)
                self.assertEqual([label for label in labels if label != '✓'], [f'{n} 本' for n in range(1, 9)])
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
                self.assertEqual(menu_text(app.choices.canvas), ['✓', '未导出优先', '书名排序', '本机加入', '最近导出'])
                app.choices.highlight(1)
                app.choices.accept()
                self.assertEqual(app.sort_button.cget('text'), '排序 · 书名排序')
                self.assertEqual(app.sort_var.get(), '书名排序')
                app.export_list()
                self.assertEqual(len(model.active), 5)
                just_exported = set(model.active)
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
                view_menu.invoke('全部书籍')
                view_menu.invoke('最近导出')
                self.assertEqual(app.sort_button.cget('text'), '排序 · 最近导出')
                self.assertEqual({book.id for book in app.visible[:5]}, just_exported)
                app.format_button.invoke()
                self.assertEqual(menu_text(app.choices.canvas), ['✓', 'EPUB', 'Markdown（含配图）', 'TXT', 'PDF'])
                for index, mode in ((1, 'Markdown'), (3, 'PDF')):
                    app.choices.highlight(index)
                    app.choices.accept()
                    self.assertIsNone(app.choices.button)
                    self.assertEqual(model.output_format, mode.lower())
                    self.assertIn(mode, app.format_button.cget('text'))
                    model.scanning.result(timeout=3)
                    model.tick()
                    app.render()
                    self.assertEqual(app.tabs['已导出'].cget('text'), '已导出  0')
                    app.format_button.invoke()
                app.choices.highlight(0)
                app.choices.accept()
                model.scanning.result(timeout=3)
                model.tick()
                app.render()
                self.assertEqual(app.tabs['已导出'].cget('text'), '已导出  80')
            finally:
                gate.set()
                model.pool.shutdown(wait=True)
                for timer in root.tk.splitlist(root.tk.call('after', 'info')):
                    root.tk.call('after', 'cancel', timer)
                root.destroy()
