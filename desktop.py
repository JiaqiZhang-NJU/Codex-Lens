"""Windows notification area, hover status and an opt-in per-user startup entry."""

import os
import sys
from queue import SimpleQueue
from time import monotonic, time

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup(enabled=None, registry=None):
    if registry is None:
        import winreg as registry
    command = f'"{sys.executable}" --background'
    access = registry.KEY_QUERY_VALUE | (
        registry.KEY_SET_VALUE if enabled is not None else 0
    )
    try:
        key = registry.OpenKey(registry.HKEY_CURRENT_USER, RUN, 0, access)
    except FileNotFoundError:
        if not enabled:
            return False
        key = registry.CreateKeyEx(registry.HKEY_CURRENT_USER, RUN, 0, access)
    with key:
        try:
            previous = registry.QueryValueEx(key, "CodexLens")[0]
        except FileNotFoundError:
            previous = ""
        if enabled is True:
            registry.SetValueEx(key, "CodexLens", 0, registry.REG_SZ, command)
        elif enabled is False and previous == command:
            registry.DeleteValue(key, "CodexLens")
        try:
            return registry.QueryValueEx(key, "CodexLens")[0] == command
        except FileNotFoundError:
            return False


def tooltip(quotas, now):
    if not quotas:
        return "Codex Lens · 暂无额度快照"
    q = quotas[0]
    labels = []
    for w in q["windows"]:
        m = w["minutes"]
        name = (
            "每周" if m == 10080 else f"{m // 60} 小时" if m % 60 == 0 else f"{m} 分钟"
        )
        left = (
            f"{100 - w['used']:.1f}%"
            if not w.get("invalid") and now < w["reset"]
            else "等待更新"
        )
        old = "（旧快照）" if now - w.get("time", q["time"]) > 21600000 else ""
        labels.append(f"{name}剩余 {left}{old}")
    return ("Codex Lens · " + " · ".join(labels))[:125]


class Desktop:
    def __init__(self):
        self.queue = SimpleQueue()
        self.icon = None
        self.until = 0
        self.retry = 0
        self.warning = ""
        self.keep = False
        self.callback = lambda action: None

    def notify(self, text):
        self.queue.put(text)

    def pump(self, quotas=()):
        if os.name != "nt" or monotonic() < self.retry:
            return
        try:
            if not self.icon and (self.keep or not self.queue.empty()):
                self.icon = Icon(self.callback)
                self.warning = ""
            if self.icon:
                if not self.queue.empty():
                    self.until = monotonic() + 30
                    self.icon.notice(self.queue.get_nowait())
                self.icon.update(tooltip(quotas, time() * 1000))
                self.icon.pump()
                if not self.keep and self.until and monotonic() >= self.until:
                    self.close()
        except OSError:
            self.warning = "系统托盘或通知暂时不可用，将自动重试。"
            self.retry = monotonic() + 60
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

    CALLBACK = 0x8010
    WindowProc = ct.WINFUNCTYPE(ct.c_ssize_t, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
    user.SetWindowLongPtrW.argtypes = [w.HWND, ct.c_int, ct.c_void_p]
    user.SetWindowLongPtrW.restype = ct.c_void_p
    user.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user.DefWindowProcW.restype = ct.c_ssize_t
    user.CreatePopupMenu.restype = w.HMENU
    user.SetForegroundWindow.argtypes = [w.HWND]
    user.AppendMenuW.argtypes = [w.HMENU, w.UINT, ct.c_size_t, w.LPCWSTR]
    user.TrackPopupMenu.argtypes = [
        w.HMENU,
        w.UINT,
        ct.c_int,
        ct.c_int,
        ct.c_int,
        w.HWND,
        w.LPVOID,
    ]
    user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user.DestroyMenu.argtypes = [w.HMENU]
    user.RegisterWindowMessageW.argtypes = [w.LPCWSTR]
    taskbar = user.RegisterWindowMessageW("TaskbarCreated")

    class Icon:
        def __init__(self, callback):
            from pathlib import Path

            self.callback = callback
            self.proc = WindowProc(self.window)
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
            self.original = user.SetWindowLongPtrW(
                d.hwnd, -4, ct.cast(self.proc, ct.c_void_p)
            )
            d.uid = 1
            d.tip = "Codex Lens"
            d.message = CALLBACK
            d.icon = user.LoadImageW(
                None, str(Path(__file__).with_name("app.ico")), 1, 16, 16, 0x10
            )
            if not self.original or not d.icon or not self.register():
                self.close()
                raise OSError("icon registration")

        def register(self):
            self.d.flags = 1 | 2 | 4
            return shell.Shell_NotifyIconW(0, ct.byref(self.d))

        def window(self, hwnd, msg, wp, lp):
            if msg == CALLBACK:
                if lp in (0x202, 0x405):
                    self.callback("open")
                elif lp == 0x205:
                    self.menu()
                return 0
            if taskbar and msg == taskbar:
                self.register()
                return 0
            return user.DefWindowProcW(hwnd, msg, wp, lp)

        def menu(self):
            menu = user.CreatePopupMenu()
            if not menu:
                return
            try:
                pos = w.POINT()
                user.GetCursorPos(ct.byref(pos))
                items = [
                    ("打开面板", "open"),
                    ("额度管理", "quota"),
                    ("立即扫描", "scan"),
                    ("退出 Codex Lens", "exit"),
                ]
                for i, (name, _) in enumerate(items, 1):
                    user.AppendMenuW(menu, 0, i, name)
                user.SetForegroundWindow(self.d.hwnd)
                chosen = user.TrackPopupMenu(
                    menu, 0x102, pos.x, pos.y, 0, self.d.hwnd, None
                )
                user.PostMessageW(self.d.hwnd, 0, 0, 0)
                if 1 <= chosen <= len(items):
                    self.callback(items[chosen - 1][1])
            finally:
                user.DestroyMenu(menu)

        def update(self, text):
            if self.d.tip == text:
                return
            self.d.flags = 4
            self.d.tip = text
            if not shell.Shell_NotifyIconW(1, ct.byref(self.d)):
                raise OSError("icon update")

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
                if self.original:
                    user.SetWindowLongPtrW(self.d.hwnd, -4, self.original)
                user.DestroyWindow(self.d.hwnd)
            if self.d.icon:
                user.DestroyIcon(self.d.icon)
