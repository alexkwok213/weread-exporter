"""Keep Windows moving and resizing the main window around its client title bar."""
from ctypes import POINTER, WINFUNCTYPE, WinError, byref, c_int, c_short, c_size_t, c_ssize_t, cast, sizeof, windll
from ctypes import wintypes as win
from hashlib import sha256
import os
from time import monotonic, sleep

from win_state import BusyError, writer_session

SWP_FRAMECHANGED = 0x0020
SWP_KEEP_GEOMETRY = 0x0017  # NOSIZE, NOMOVE, NOZORDER, NOACTIVATE
SW_RESTORE = 9
WM_ERASEBKGND = 0x0014
WM_NCDESTROY = 0x0082
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_NCLBUTTONDOWN = 0x00A1
WM_SYSCOMMAND = 0x0112
WM_SIZING = 0x0214
WM_ENTERSIZEMOVE, WM_EXITSIZEMOVE = 0x0231, 0x0232
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
SC_MINIMIZE, SC_MAXIMIZE, SC_RESTORE = 0xF020, 0xF030, 0xF120
WHITE_BRUSH, DC_BRUSH = 0, 18
CLR_INVALID = 0xFFFFFFFF

# SetWindowSubclass owns no Python reference to the callback.
_Subclass = WINFUNCTYPE(c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM, c_size_t, c_size_t)
_user = windll.user32
_gdi = windll.gdi32
_controls = windll.comctl32
_user.SetWindowPos.argtypes = (win.HWND, win.HWND, win.INT, win.INT, win.INT, win.INT, win.UINT)
_user.GetWindowRect.argtypes = (win.HWND, win.LPRECT)
_user.GetClientRect.argtypes = (win.HWND, win.LPRECT)
_get_dpi_for_window = getattr(_user, 'GetDpiForWindow', None)
if _get_dpi_for_window is not None:
    _get_dpi_for_window.argtypes, _get_dpi_for_window.restype = (win.HWND,), win.UINT
_user.FillRect.argtypes = (win.HDC, win.LPRECT, win.HBRUSH)
_user.IsZoomed.argtypes = (win.HWND,)
_user.IsIconic.argtypes = (win.HWND,)
_user.IsWindowVisible.argtypes = (win.HWND,)
_user.FindWindowExW.argtypes = (win.HWND, win.HWND, win.LPCWSTR, win.LPCWSTR)
_user.FindWindowExW.restype = win.HWND
_user.SetPropW.argtypes = (win.HWND, win.LPCWSTR, win.HANDLE)
_user.GetPropW.argtypes = _user.RemovePropW.argtypes = (win.HWND, win.LPCWSTR)
_user.GetPropW.restype = _user.RemovePropW.restype = win.HANDLE
_user.ShowWindowAsync.argtypes = (win.HWND, win.INT)
_user.SetForegroundWindow.argtypes = (win.HWND,)
_user.PostMessageW.argtypes = (win.HWND, win.UINT, win.WPARAM, win.LPARAM)
_gdi.GetStockObject.argtypes = (win.INT,)
_gdi.GetStockObject.restype = win.HGDIOBJ
_gdi.SetDCBrushColor.argtypes = (win.HDC, win.COLORREF)
_gdi.SetDCBrushColor.restype = win.COLORREF
_controls.SetWindowSubclass.argtypes = (win.HWND, _Subclass, c_size_t, c_size_t)
_controls.RemoveWindowSubclass.argtypes = (win.HWND, _Subclass, c_size_t)
_controls.DefSubclassProc.argtypes = (win.HWND, win.UINT, win.WPARAM, win.LPARAM)
_controls.DefSubclassProc.restype = c_ssize_t


def window_dpi(window):
    return (_get_dpi_for_window(window) or 96) if _get_dpi_for_window else 96


def activate_existing_window(instance):
    window = _user.FindWindowExW(None, None, None, None)
    while window:
        if _user.GetPropW(window, instance) and _user.IsWindowVisible(window):
            if _user.IsIconic(window):
                _user.ShowWindowAsync(window, SW_RESTORE)
            _user.SetForegroundWindow(window)
            return True
        window = _user.FindWindowExW(None, window, None, None)
    return False


def run_desktop(path, launch, show_busy):
    instance = 'WeReadExporter.Desktop.' + sha256(os.path.normcase(os.path.abspath(path)).encode()).hexdigest()
    try:
        with writer_session(path):
            return launch(instance)
    except BusyError as exc:
        # A simultaneous launch may take the lock before its window is ready.
        deadline = monotonic() + 1
        while not activate_existing_window(instance):
            if monotonic() >= deadline:
                show_busy(exc)
                return 3
            sleep(.05)
    return 0


def client_titlebar(window, message, wparam, lparam):
    # Leave the native sizing borders and system transitions in place.
    client = cast(lparam, POINTER(win.RECT)).contents
    top, bottom = client.top, client.bottom
    _controls.DefSubclassProc(window, message, wparam, lparam)
    client.top = top + bottom - client.bottom
    return 0


def bind_window_event(window, sequence, callback):
    # A toplevel's ordinary widget tag is also present on all of its children.
    tag = f'WindowEvents:{window}'
    tags = window.bindtags()
    if tag not in tags:
        window.bindtags((tag, *tags))
    window.bind_class(tag, sequence, callback, add='+')


class WindowFrame:
    def __init__(self, root, drag_area, maximize_button):
        # Realize Tk's outer HWND before changing its frame, even while withdrawn.
        root.update_idletasks()
        self.window = int(root.wm_frame(), 0)
        content = root.winfo_id()
        self.drag_area = drag_area.winfo_id()
        self.maximize_button = maximize_button.winfo_id()
        red, green, blue = (value >> 8 for value in root.winfo_rgb(root.cget('background')))
        self.background_color = red | (green << 8) | (blue << 16)
        self.in_size_move = False
        self.resizing = False
        self.instance = None
        self.callback = _Subclass(self.window_proc)
        if not _controls.SetWindowSubclass(self.window, self.callback, 1, 0):
            raise WinError()
        if (not _controls.SetWindowSubclass(content, self.callback, 1, 0) or
                not _user.SetWindowPos(self.window, None, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_KEEP_GEOMETRY)):
            error = WinError()
            _controls.RemoveWindowSubclass(content, self.callback, 1)
            _controls.RemoveWindowSubclass(self.window, self.callback, 1)
            raise error

    def mark_running(self, instance):
        if _user.SetPropW(self.window, instance, 1):
            self.instance = instance

    @staticmethod
    def contains(window, x, y):
        box = win.RECT()
        return (_user.GetWindowRect(window, byref(box)) and
                box.left <= x < box.right and box.top <= y < box.bottom)

    def window_proc(self, window, message, wparam, lparam, key, data):
        if message == WM_ERASEBKGND:
            # Both the native frame and Tk's inner HWND expose new pixels while
            # the widget layout is catching up. The paint DC clips the fill.
            return self.paint_background(window, wparam)
        if message == WM_NCDESTROY:
            if window == self.window and self.instance:
                _user.RemovePropW(window, self.instance)
            _controls.RemoveWindowSubclass(window, self.callback, key)
        if window != self.window:
            return _controls.DefSubclassProc(window, message, wparam, lparam)
        if message == WM_NCCALCSIZE:
            return client_titlebar(window, message, wparam, lparam)
        if message == WM_ENTERSIZEMOVE:
            self.in_size_move = True
        elif message == WM_SIZING:
            self.resizing = self.in_size_move
        elif message == WM_EXITSIZEMOVE:
            self.in_size_move = self.resizing = False
        # Tk handles WM_WINDOWPOSCHANGED during the native sizing loop, so
        # its client follows the frame on each change of the window bounds.
        result = _controls.DefSubclassProc(window, message, wparam, lparam)
        if message == WM_NCHITTEST and result == HTCLIENT:
            x, y = c_short(lparam).value, c_short(lparam >> 16).value
            if self.contains(self.maximize_button, x, y):
                return HTMAXBUTTON
            if self.contains(self.drag_area, x, y):
                return HTCAPTION
        return result

    def paint_background(self, window, dc):
        rect = win.RECT()
        if not _user.GetClientRect(window, byref(rect)):
            return 0
        previous = _gdi.SetDCBrushColor(dc, self.background_color)
        if previous == CLR_INVALID:
            return 0
        try:
            return _user.FillRect(dc, byref(rect), _gdi.GetStockObject(DC_BRUSH))
        finally:
            _gdi.SetDCBrushColor(dc, previous)

    def begin_drag(self, event):
        # The Tk drag strip is a child HWND. Hand its press to the frame so
        # Windows runs the normal move loop, including dragging from maximized.
        _user.ReleaseCapture()
        position = (event.x_root & 0xffff) | ((event.y_root & 0xffff) << 16)
        _user.PostMessageW(self.window, WM_NCLBUTTONDOWN, HTCAPTION, position)
        return 'break'

    def is_maximized(self):
        return bool(_user.IsZoomed(self.window))

    def minimize(self):
        _user.PostMessageW(self.window, WM_SYSCOMMAND, SC_MINIMIZE, 0)

    def toggle_maximize(self):
        command = SC_RESTORE if self.is_maximized() else SC_MAXIMIZE
        _user.PostMessageW(self.window, WM_SYSCOMMAND, command, 0)


class WebViewFrame:
    def __init__(self, window, instance):
        self.window, self.instance = window, instance
        self.sizing = False
        self.callback = _Subclass(self.window_proc)
        self.attach(window)
        if not _user.SetWindowPos(window, None, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_KEEP_GEOMETRY):
            _controls.RemoveWindowSubclass(window, self.callback, 1)
            raise WinError()
        _user.SetPropW(window, instance, 1)

    def attach(self, window):
        if not _controls.SetWindowSubclass(window, self.callback, 1, 0):
            raise WinError()

    def window_proc(self, window, message, wparam, lparam, key, data):
        if message == WM_ERASEBKGND and wparam:
            return self.paint_background(window, wparam)
        if message == WM_NCDESTROY:
            if window == self.window:
                _user.RemovePropW(window, self.instance)
            _controls.RemoveWindowSubclass(window, self.callback, key)
        if window != self.window:
            return _controls.DefSubclassProc(window, message, wparam, lparam)
        if message == WM_NCCALCSIZE:
            return client_titlebar(window, message, wparam, lparam)
        if message == WM_ENTERSIZEMOVE:
            self.sizing = True
        elif message == WM_EXITSIZEMOVE:
            self.sizing = False
        return _controls.DefSubclassProc(window, message, wparam, lparam)

    @staticmethod
    def paint_background(window, dc):
        rect = win.RECT()
        if not _user.GetClientRect(window, byref(rect)):
            return 0
        # Match the title bar and sidebar in desktop.css when their browser
        # surfaces have yet to cover a newly exposed part of the window.
        scale = window_dpi(window) / 96
        title_bottom = min(rect.bottom, round(36 * scale))
        sidebar_right = min(rect.right, round(182 * scale))
        previous = _gdi.SetDCBrushColor(dc, 0xf9f4f1)
        if previous == CLR_INVALID:
            return _user.FillRect(dc, byref(rect), _gdi.GetStockObject(WHITE_BRUSH))
        try:
            brush = _gdi.GetStockObject(DC_BRUSH)
            _user.FillRect(dc, byref(win.RECT(0, 0, rect.right, title_bottom)), brush)
            _user.FillRect(dc, byref(win.RECT(0, title_bottom, sidebar_right, rect.bottom)), brush)
            _user.FillRect(dc, byref(win.RECT(sidebar_right, title_bottom, rect.right, rect.bottom)),
                           _gdi.GetStockObject(WHITE_BRUSH))
        finally:
            _gdi.SetDCBrushColor(dc, previous)
        return 1

    def command(self, command):
        if command == SC_MAXIMIZE and _user.IsZoomed(self.window):
            command = SC_RESTORE
        _user.PostMessageW(self.window, WM_SYSCOMMAND, command, 0)


class MenuWindow:
    def __init__(self, popup, owner):
        # Keep an owned pop-up above its app, outside the taskbar and Alt+Tab.
        # Tk's transient flag makes an override-redirect window a Win32 child.
        popup.update_idletasks()
        self.window = int(popup.wm_frame(), 0)
        self.region_size = None
        parent = int(owner.wm_frame(), 0)
        set_owner = _user.SetWindowLongPtrW
        set_owner.argtypes = (win.HWND, win.INT, c_ssize_t)
        set_owner.restype = c_ssize_t
        set_owner(self.window, -8, parent)  # GWLP_HWNDPARENT

        dwm = windll.dwmapi
        dwm.DwmSetWindowAttribute.argtypes = (win.HWND, win.DWORD, win.LPCVOID, win.DWORD)
        dwm.DwmExtendFrameIntoClientArea.argtypes = (win.HWND, win.LPCVOID)
        corners = c_int(2)  # DWMWCP_ROUND
        self.dwm_corners = dwm.DwmSetWindowAttribute(self.window, 33, byref(corners), sizeof(corners)) == 0
        if self.dwm_corners:
            border = c_int(0x00eae5dc)
            dwm.DwmSetWindowAttribute(self.window, 34, byref(border), sizeof(border))
            dwm.DwmExtendFrameIntoClientArea(self.window, byref((c_int*4)(1, 1, 1, 1)))

    def place(self, x, y, width, height, radius):
        if not self.dwm_corners and (width, height) != self.region_size:
            # Windows 10 has no DWM corner preference.
            gdi = windll.gdi32
            gdi.CreateRoundRectRgn.restype = win.HRGN
            gdi.DeleteObject.argtypes = (win.HGDIOBJ,)
            _user.SetWindowRgn.argtypes = (win.HWND, win.HRGN, win.BOOL)
            region = gdi.CreateRoundRectRgn(0, 0, width+1, height+1, radius*2, radius*2)
            if region:
                if _user.SetWindowRgn(self.window, region, True):
                    self.region_size = (width, height)
                else:
                    gdi.DeleteObject(region)
        _user.SetWindowPos(self.window, None, x, y, width, height, 0x0014)  # NOZORDER, NOACTIVATE
