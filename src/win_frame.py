"""Keep Windows moving and resizing the main window around its client title bar."""
from ctypes import WINFUNCTYPE, WinError, byref, c_int, c_short, c_size_t, c_ssize_t, sizeof, windll
from ctypes import wintypes as win

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
SWP_FRAMECHANGED = 0x0020
SWP_KEEP_GEOMETRY = 0x0017  # NOSIZE, NOMOVE, NOZORDER, NOACTIVATE
WM_NCHITTEST = 0x0084
WM_NCDESTROY = 0x0082
WM_NCLBUTTONDOWN = 0x00A1
HTCLIENT, HTCAPTION, HTMAXBUTTON = 1, 2, 9
SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 3, 6, 9

# SetWindowSubclass owns no Python reference to the callback.
_Subclass = WINFUNCTYPE(c_ssize_t, win.HWND, win.UINT, win.WPARAM, win.LPARAM, c_size_t, c_size_t)
_user = windll.user32
_controls = windll.comctl32
_user.GetWindowLongW.argtypes = (win.HWND, win.INT)
_user.SetWindowLongW.argtypes = (win.HWND, win.INT, win.LONG)
_user.SetWindowPos.argtypes = (win.HWND, win.HWND, win.INT, win.INT, win.INT, win.INT, win.UINT)
_user.GetWindowRect.argtypes = (win.HWND, win.LPRECT)
_user.IsZoomed.argtypes = (win.HWND,)
_user.ShowWindow.argtypes = (win.HWND, win.INT)
_user.PostMessageW.argtypes = (win.HWND, win.UINT, win.WPARAM, win.LPARAM)
_controls.SetWindowSubclass.argtypes = (win.HWND, _Subclass, c_size_t, c_size_t)
_controls.RemoveWindowSubclass.argtypes = (win.HWND, _Subclass, c_size_t)
_controls.DefSubclassProc.argtypes = (win.HWND, win.UINT, win.WPARAM, win.LPARAM)
_controls.DefSubclassProc.restype = c_ssize_t


class WindowFrame:
    def __init__(self, root, drag_area, maximize_button):
        # Realize Tk's outer HWND before changing its frame, even while withdrawn.
        root.update_idletasks()
        self.window = int(root.wm_frame(), 0)
        self.drag_area = drag_area.winfo_id()
        self.maximize_button = maximize_button.winfo_id()
        self.callback = _Subclass(self.window_proc)
        if not _controls.SetWindowSubclass(self.window, self.callback, 1, 0):
            raise WinError()
        # Keep the sizing frame and system menu when replacing the caption.
        style = _user.GetWindowLongW(self.window, GWL_STYLE)
        previous = _user.SetWindowLongW(self.window, GWL_STYLE, style & ~WS_CAPTION)
        if not previous or not _user.SetWindowPos(self.window, None, 0, 0, 0, 0,
                                                  SWP_FRAMECHANGED | SWP_KEEP_GEOMETRY):
            error = WinError()
            _controls.RemoveWindowSubclass(self.window, self.callback, 1)
            _user.SetWindowLongW(self.window, GWL_STYLE, style)
            raise error

    @staticmethod
    def contains(window, x, y):
        box = win.RECT()
        return (_user.GetWindowRect(window, byref(box)) and
                box.left <= x < box.right and box.top <= y < box.bottom)

    def window_proc(self, window, message, wparam, lparam, key, data):
        if message == WM_NCDESTROY:
            _controls.RemoveWindowSubclass(window, self.callback, key)
        result = _controls.DefSubclassProc(window, message, wparam, lparam)
        if message == WM_NCHITTEST and result == HTCLIENT:
            x, y = c_short(lparam).value, c_short(lparam >> 16).value
            if self.contains(self.maximize_button, x, y):
                return HTMAXBUTTON
            if self.contains(self.drag_area, x, y):
                return HTCAPTION
        return result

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
        _user.ShowWindow(self.window, SW_MINIMIZE)

    def toggle_maximize(self):
        _user.ShowWindow(self.window, SW_RESTORE if self.is_maximized() else SW_MAXIMIZE)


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
