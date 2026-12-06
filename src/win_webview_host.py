"""Native WinForms host for trusted, bundled WebView2 content."""
from ctypes import WinDLL, c_uint, c_void_p, windll
import json
import os
from pathlib import Path
from queue import Empty, SimpleQueue
import subprocess
import sys
from threading import Thread as Worker
from time import monotonic
import webbrowser

from pythonnet import load

from text_export import FORMATS
from win_frame import SC_MAXIMIZE, SC_MINIMIZE, WebViewFrame
from win_library import CacheNotFound, find_disk
from win_model import Model
from win_updates import RELEASES_URL, VERSION, latest_windows_release, version_number
from win_webview import LibraryView

APP_HOST = 'weread-exporter.local'
APP_URL = f'https://{APP_HOST}/index.html'
ROOT = Path(sys._MEIPASS) if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
ASSETS = ROOT / ('win_web' if getattr(sys, 'frozen', False) else 'src/win_web')
SDK = ROOT / ('webview2-sdk' if getattr(sys, 'frozen', False) else 'build/webview2-sdk')
REFRESH_INTERVAL = 15

# Configure DPI before WinForms creates its first window. WebView2 uses the
# monitor's rasterization scale for browser pixels and native edge resizing.
set_dpi = getattr(windll.user32, 'SetProcessDpiAwarenessContext', None)
if set_dpi is not None:
    set_dpi.argtypes = (c_void_p,)
    set_dpi(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2

load('netfx')
import clr

clr.AddReference('System.Windows.Forms')
clr.AddReference('System.Drawing')
_loader = WinDLL(str(SDK / 'WebView2Loader.dll'))
clr.AddReference(str(SDK / 'Microsoft.Web.WebView2.Core.dll'))
clr.AddReference(str(SDK / 'Microsoft.Web.WebView2.WinForms.dll'))

from Microsoft.Web.WebView2.Core import (CoreWebView2Environment, CoreWebView2HostResourceAccessKind,
                                       WebView2RuntimeNotFoundException)
from Microsoft.Web.WebView2.WinForms import CoreWebView2CreationProperties, WebView2
from System import Action
from System.Drawing import Color, Icon, Size
from System.Threading import ApartmentState, Thread, ThreadStart
from System.Windows.Forms import (Application, DialogResult, DockStyle, FolderBrowserDialog, Form,
                                  FormStartPosition, FormWindowState, MessageBox, OpenFileDialog, Screen, Timer)


class DesktopHost:
    def __init__(self, model, instance):
        self.model = model
        self.library = LibraryView(model)
        self.ready = False
        self.exit_code = 0
        self.revision = -1
        self.maximized = None
        self.next_refresh = monotonic() + .15
        self.update_results = SimpleQueue()
        self.checking_updates = False
        self.choosing_path = False
        self.update_url = RELEASES_URL
        self.form = Form()
        self.form.Text = '微信读书导出助手'
        self.form.Icon = Icon(str(ROOT / 'icons/windows.ico'))
        self.form.BackColor = Color.White
        self.form.StartPosition = FormStartPosition.CenterScreen
        hwnd = self.form.Handle.ToInt64()
        self.frame = WebViewFrame(hwnd, instance)
        dpi_for_window = getattr(windll.user32, 'GetDpiForWindow', None)
        if dpi_for_window is not None:
            dpi_for_window.argtypes, dpi_for_window.restype = (c_void_p,), c_uint
        scale = (dpi_for_window(hwnd) or 96) / 96 if dpi_for_window else 1
        area = Screen.FromControl(self.form).WorkingArea
        width = min(round(1060 * scale), area.Width)
        height = min(round(700 * scale), area.Height)
        self.form.MinimumSize = Size(min(width, round(866 * scale)), min(height, round(566 * scale)))
        self.form.ClientSize = Size(width, height)

        self.view = WebView2()
        properties = CoreWebView2CreationProperties()
        properties.UserDataFolder = str(model.state_path.parent / 'webview2')
        self.view.CreationProperties = properties
        # During live resize the newly exposed area can precede the browser's
        # next frame. Let the form's white background show through that area.
        self.view.DefaultBackgroundColor = Color.Transparent
        self.view.Dock = DockStyle.Fill
        self.view.CoreWebView2InitializationCompleted += self.initialized
        self.form.Controls.Add(self.view)
        self.form.Shown += self.shown
        self.form.FormClosing += self.closing
        self.timer = Timer()
        self.timer.Interval = 100
        self.timer.Tick += self.poll

    def shown(self, *_):
        self.view.EnsureCoreWebView2Async(None)
        self.timer.Start()

    def initialized(self, _, args):
        if not args.IsSuccess:
            self.fail_startup(args.InitializationException)
            return
        core = self.view.CoreWebView2
        core.SetVirtualHostNameToFolderMapping(APP_HOST, str(ASSETS), CoreWebView2HostResourceAccessKind.Deny)
        settings = core.Settings
        settings.AreDefaultContextMenusEnabled = False
        settings.AreDevToolsEnabled = False
        settings.AreHostObjectsAllowed = False
        settings.IsZoomControlEnabled = False
        settings.IsStatusBarEnabled = False
        settings.IsNonClientRegionSupportEnabled = True
        self.view.AllowExternalDrop = False
        core.NavigationStarting += self.navigation_starting
        core.NewWindowRequested += self.new_window
        core.WebMessageReceived += self.receive
        core.Navigate(APP_URL)

    def fail_startup(self, error):
        self.exit_code = 1
        MessageBox.Show(self.form, str(error), '无法启动微信读书导出助手')
        self.form.Close()

    @staticmethod
    def navigation_starting(_, args):
        args.Cancel = str(args.Uri) != APP_URL

    @staticmethod
    def new_window(_, args):
        args.Handled = True

    def receive(self, _, args):
        if str(args.Source) != APP_URL:
            return
        try:
            message = json.loads(args.WebMessageAsJson)
        except ValueError:
            return
        if isinstance(message, dict) and isinstance(message.get('action'), str):
            # Native dialogs can pump messages. Invoke them after WebView2's event returns.
            self.form.BeginInvoke(Action(lambda: self.action(message['action'], message.get('value'))))

    def send(self, kind, **values):
        if self.ready:
            self.view.CoreWebView2.PostWebMessageAsJson(json.dumps({'kind': kind, **values}, ensure_ascii=False))

    def publish(self):
        self.send('state', view=self.library.snapshot())
        self.revision = self.model.revision

    def action(self, name, value):
        m = self.model
        if name == 'ready':
            self.ready = True
        elif not self.ready:
            return
        elif name == 'query':
            self.library.set_query(value)
        elif name == 'refresh':
            m.refresh()
        elif name == 'export-list':
            self.library.export_list()
        elif name == 'book':
            if file := self.library.row_action(value):
                self.reveal(file)
        elif name == 'auto' and isinstance(value, bool):
            m.set_auto(value)
        elif name == 'limit' and type(value) is int and 1 <= value <= 8:
            m.set_limit(value)
        elif name == 'format' and value in FORMATS:
            m.set_format(value)
        elif name == 'stop':
            m.stop_batch()
        elif name == 'folder':
            self.choose_folder()
        elif name == 'open-folder':
            try:
                m.output.mkdir(parents=True, exist_ok=True)
                os.startfile(m.output)
            except OSError as exc:
                self.notice('无法打开导出文件夹', str(exc))
        elif name == 'cache':
            self.choose_cache()
        elif name == 'automatic-cache':
            m.set_cache_path(None)
        elif name == 'error':
            self.handle_error()
        elif name == 'show-app':
            self.reveal(sys.executable)
        elif name == 'releases':
            webbrowser.open(RELEASES_URL)
        elif name == 'update-release':
            webbrowser.open(self.update_url)
        elif name == 'updates':
            self.check_updates()
            return
        elif name == 'minimize':
            self.frame.command(SC_MINIMIZE)
            return
        elif name == 'maximize':
            self.frame.command(SC_MAXIMIZE)
            return
        elif name == 'close':
            self.form.Close()
            return
        else:
            return
        self.publish()

    def reveal(self, file):
        try:
            subprocess.Popen(['explorer.exe', '/select,', str(Path(file).resolve())])
        except OSError as exc:
            self.notice('无法显示文件', str(exc))

    def choose_folder(self):
        if self.model.busy or self.model.batch_running:
            return
        dialog = FolderBrowserDialog()
        self.choosing_path = True
        try:
            dialog.Description = '选择导出位置'
            dialog.SelectedPath = str(self.model.output)
            if dialog.ShowDialog(self.form) == DialogResult.OK:
                self.model.set_output(dialog.SelectedPath)
        finally:
            self.choosing_path = False
            dialog.Dispose()

    def choose_cache(self):
        if self.model.busy or self.model.batch_running:
            return
        dialog = OpenFileDialog()
        self.choosing_path = True
        try:
            dialog.Title = '选择应用宝缓存文件（data.vhd）'
            dialog.Filter = 'VHD 虚拟磁盘 (*.vhd)|*.vhd'
            if self.model.cache_path:
                dialog.InitialDirectory = str(self.model.cache_path.parent)
            if dialog.ShowDialog(self.form) == DialogResult.OK:
                self.model.set_cache_path(dialog.FileName)
        except (CacheNotFound, PermissionError) as exc:
            self.notice('无法读取缓存', str(exc))
        finally:
            self.choosing_path = False
            dialog.Dispose()

    def handle_error(self):
        if self.model.cache_needed:
            self.choose_cache()
        elif self.model.permission_needed:
            try:
                try:
                    disk = self.model.cache_path or find_disk()
                except PermissionError as exc:
                    if not exc.filename:
                        raise
                    disk = Path(exc.filename)
                os.startfile(disk.parent)
            except OSError as exc:
                self.notice('无法打开缓存位置', str(exc))
        elif self.model.failures:
            self.library.category, self.library.search = '导出失败', ''

    def notice(self, title, text, release='', updates=False):
        self.send('dialog', title=title, text=text, release=release, updates=updates)

    def check_updates(self):
        self.notice('检查更新', f'当前版本 {VERSION}\n正在检查 Windows 发布版…', updates=True)
        if not self.checking_updates:
            self.checking_updates = True
            Worker(target=self.load_release, daemon=True).start()

    def load_release(self):
        try:
            tag = latest_windows_release()
        except (OSError, ValueError):
            tag = None
        self.update_results.put(tag)

    def poll(self, *_):
        # Sizing is native and the browser handles reflow. Hold any unrelated
        # book-list updates until after the drag so they can't interrupt it.
        if not self.ready or self.frame.sizing or self.choosing_path:
            return
        m = self.model
        if monotonic() >= self.next_refresh:
            m.refresh()
            self.next_refresh = monotonic() + REFRESH_INTERVAL
        m.tick()
        if m.closing and not m.busy:
            self.form.Close()
            return
        if self.revision != m.revision:
            self.publish()
        maximized = self.form.WindowState == FormWindowState.Maximized
        if maximized != self.maximized:
            self.maximized = maximized
            self.send('caption', maximized=maximized)
        try:
            tag = self.update_results.get_nowait()
        except Empty:
            return
        self.checking_updates = False
        self.update_url = f'{RELEASES_URL}/tag/{tag}' if tag else RELEASES_URL
        if tag:
            status = '发现新版，可在发布页下载安装包。' if version_number(tag) > version_number(VERSION) else '未发现更高版本。'
            text = f'最新 Windows 发布版 {tag.removeprefix("v")}\n{status}'
        else:
            text = '暂时无法检查更新。可以打开发布页手动查看。'
        self.send('update-result', text=f'当前版本 {VERSION}\n{text}')

    def closing(self, _, args):
        if self.model.busy:
            args.Cancel = True
            self.model.closing = True
            self.model.stop_batch()
            self.model.message = '正在完成当前任务，随后退出…'
            self.publish()

    def run(self):
        try:
            Application.Run(self.form)
        finally:
            self.timer.Dispose()
            self.form.Dispose()
            self.model.close()
        return self.exit_code


def run_webview(path, instance):
    try:
        CoreWebView2Environment.GetAvailableBrowserVersionString(None)
    except WebView2RuntimeNotFoundException:
        # The portable build works on Windows 10 machines without Evergreen.
        return None
    result = SimpleQueue()

    def run():
        Application.EnableVisualStyles()
        try:
            result.put(DesktopHost(Model(path), instance).run())
        except Exception as exc:
            result.put(1)
            MessageBox.Show(str(exc), '无法启动微信读书导出助手')

    thread = Thread(ThreadStart(run))
    thread.SetApartmentState(ApartmentState.STA)
    thread.Start()
    thread.Join()
    return result.get()
