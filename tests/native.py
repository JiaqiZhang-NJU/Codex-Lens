"""Optional Windows interactive-session smoke test. Closes its temporary icon on exit."""

import sys
from pathlib import Path
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import desktop


def smoke():
    events = []
    icon = desktop.Icon(events.append)
    try:
        now = int(time.time() * 1000)
        text = desktop.tooltip(
            [dict(time=now, windows=[dict(minutes=300, reset=now + 900000, used=28)])],
            now,
        )
        icon.update(text)
        assert "72.0%" in icon.d.tip
        desktop.user.PostMessageW(icon.d.hwnd, desktop.CALLBACK, 1, 0x202)
        icon.pump()
        assert events == ["open"], events
        # Check notification packing without sending a real toast.
        old = desktop.shell.Shell_NotifyIconW
        try:
            desktop.shell.Shell_NotifyIconW = lambda kind, pointer: kind == 1
            icon.notice("模拟提醒")
            assert icon.d.info == "模拟提醒"
        finally:
            desktop.shell.Shell_NotifyIconW = old
        print("Tray registration, native tooltip, callback and notice payload checked")
    finally:
        icon.close()


if __name__ == "__main__":
    smoke()
