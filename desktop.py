"""Windows shell adapter. Only opt-in notices create a temporary tray icon."""

import os
from queue import SimpleQueue
from time import monotonic


class Desktop:
    def __init__(self):
        self.queue = SimpleQueue()
        self.icon = None
        self.until = 0
        self.warning = ""

    def notify(self, text):
        self.queue.put(text)

    def pump(self):
        if os.name != "nt":
            return
        try:
            if not self.queue.empty():
                text = self.queue.get_nowait()
                if not self.icon:
                    self.icon = Icon()
                self.until = monotonic() + 30
                self.icon.notice(text)
                self.warning = ""
            if self.icon:
                self.icon.pump()
                if self.until and monotonic() >= self.until:
                    self.close()
        except OSError:
            self.warning = "系统通知不可用，请检查 Windows 通知设置。"
            self.close()

    def close(self):
        if self.icon:
            self.icon.close()
            self.icon = None


if os.name == "nt":
    import ctypes as ct
    from ctypes import wintypes as w

    user = ct.WinDLL("user32", use_last_error=True)
    shell = ct.WinDLL("shell32", use_last_error=True)

    class NotifyData(ct.Structure):
        _fields_ = [
            ("size", w.DWORD),
            ("hwnd", w.HWND),
            ("uid", w.UINT),
            ("flags", w.UINT),
            ("message", w.UINT),
            ("icon", w.HICON),
            ("tip", w.WCHAR * 128),
            ("state", w.DWORD),
            ("mask", w.DWORD),
            ("info", w.WCHAR * 256),
            ("timeout", w.UINT),
            ("title", w.WCHAR * 64),
            ("style", w.DWORD),
            ("guid", ct.c_byte * 16),
            ("balloon", w.HICON),
        ]

    user.CreateWindowExW.argtypes = [
        w.DWORD,
        w.LPCWSTR,
        w.LPCWSTR,
        w.DWORD,
        ct.c_int,
        ct.c_int,
        ct.c_int,
        ct.c_int,
        w.HWND,
        w.HMENU,
        w.HINSTANCE,
        w.LPVOID,
    ]
    user.CreateWindowExW.restype = w.HWND
    user.LoadImageW.argtypes = [
        w.HINSTANCE,
        w.LPCWSTR,
        w.UINT,
        ct.c_int,
        ct.c_int,
        w.UINT,
    ]
    user.LoadImageW.restype = w.HANDLE
    user.DestroyWindow.argtypes = [w.HWND]
    user.DestroyIcon.argtypes = [w.HICON]
    shell.Shell_NotifyIconW.argtypes = [w.DWORD, ct.POINTER(NotifyData)]
    shell.Shell_NotifyIconW.restype = w.BOOL

    class Icon:
        def __init__(self):
            from pathlib import Path

            self.d = NotifyData()
            d = self.d
            d.size = ct.sizeof(d)
            d.hwnd = user.CreateWindowExW(
                0,
                "STATIC",
                "Codex Lens",
                0x80000000,
                0,
                0,
                0,
                0,
                None,
                None,
                None,
                None,
            )
            if not d.hwnd:
                raise ct.WinError(ct.get_last_error())
            d.uid = 1
            d.tip = "Codex Lens"
            d.icon = user.LoadImageW(
                None, str(Path(__file__).with_name("app.ico")), 1, 16, 16, 0x10
            )
            d.flags = 2 | 4
            if not d.icon or not shell.Shell_NotifyIconW(0, ct.byref(d)):
                self.close()
                raise OSError("icon registration")

        def notice(self, text):
            self.d.flags = 16
            self.d.title = "Codex Lens · 额度提醒"
            self.d.info = text[:250]
            self.d.style = 1
            if not shell.Shell_NotifyIconW(1, ct.byref(self.d)):
                raise OSError("notification")

        def pump(self):
            msg = w.MSG()
            while user.PeekMessageW(ct.byref(msg), None, 0, 0, 1):
                user.TranslateMessage(ct.byref(msg))
                user.DispatchMessageW(ct.byref(msg))

        def close(self):
            shell.Shell_NotifyIconW(2, ct.byref(self.d))
            if self.d.hwnd:
                user.DestroyWindow(self.d.hwnd)
            if self.d.icon:
                user.DestroyIcon(self.d.icon)
