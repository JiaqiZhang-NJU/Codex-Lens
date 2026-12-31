"""Windows directory change flags plus stat checks for writers that keep a file open."""

from time import monotonic
import os

if os.name == "nt":
    import ctypes as ct
    from ctypes import wintypes as w

    api = ct.WinDLL("kernel32", use_last_error=True)
    api.FindFirstChangeNotificationW.argtypes = [w.LPCWSTR, w.BOOL, w.DWORD]
    api.FindFirstChangeNotificationW.restype = w.HANDLE
    api.FindNextChangeNotification.argtypes = [w.HANDLE]
    api.FindCloseChangeNotification.argtypes = [w.HANDLE]
    api.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
    api.WaitForSingleObject.restype = w.DWORD


class Watch:
    def __init__(self, roots):
        self.paths = [r / p for r in roots for p in ("sessions", "archived_sessions")]
        self.handles = {}
        self.recent = []
        self.last = 0
        self.roots = roots

    def close(self):
        for handle in self.handles.values():
            api.FindCloseChangeNotification(handle)
        self.handles.clear()

    def arm(self):
        if os.name != "nt":
            return
        for directory in self.paths:
            if directory in self.handles or not directory.is_dir():
                continue
            handle = api.FindFirstChangeNotificationW(
                str(directory), True, 1 | 2 | 8 | 16
            )
            if handle and handle != ct.c_void_p(-1).value:
                self.handles[directory] = handle

    def scanned(self, index):
        candidates = [
            (s["mtime"], s["size"], path)
            for path, s in index.files.items()
            if path.suffix == ".jsonl"
        ]
        self.recent = sorted(candidates, reverse=True)[:12]
        self.last = monotonic()
        self.title_stat = index.title_stat
        self.arm()

    def changed(self):
        if os.name != "nt" or monotonic() - self.last >= 30 or not self.last:
            return True
        for directory in self.paths:
            if directory not in self.handles:
                if directory.exists():
                    return True
                continue
            handle = self.handles[directory]
            result = api.WaitForSingleObject(handle, 0)
            if result == 258:
                continue
            if result != 0 or not api.FindNextChangeNotification(handle):
                api.FindCloseChangeNotification(handle)
                del self.handles[directory]
            return True
        for root, old in zip(self.roots, self.title_stat):
            try:
                st = (root / "session_index.jsonl").stat()
                if (st.st_mtime_ns, st.st_size) != old:
                    return True
            except OSError:
                if old:
                    return True
        for mtime, size, path in self.recent:
            try:
                st = path.stat()
            except OSError:
                return True
            if st.st_size != size or st.st_mtime_ns != mtime:
                return True
        return False
