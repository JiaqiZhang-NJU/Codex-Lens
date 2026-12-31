"""Codex Lens desktop entry point. No public listeners, telemetry or remote assets."""

from __future__ import annotations
import argparse
import gzip
import hashlib
import http.server
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import time
import webbrowser
from urllib.parse import urlparse

import logs
import metrics
from alerts import Alerts
from desktop import Desktop

WEB = Path(__file__).parent / "web"
ASSETS = {
    "": ("index.html", "text/html"),
    "main.css": ("main.css", "text/css"),
    "quota.js": ("quota.js", "text/javascript"),
    "main.js": ("main.js", "text/javascript"),
    "calc.js": ("calc.js", "text/javascript"),
    "logo.svg": ("logo.svg", "image/svg+xml"),
    "widgets.js": ("widgets.js", "text/javascript"),
    "views.js": ("views.js", "text/javascript"),
    "NOTICE.txt": ("NOTICE.txt", "text/plain"),
}
INTERVAL = 4


def encode(d):
    return json.dumps(
        d, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode()


def save_json(file, obj):
    tmp = file.with_suffix(".tmp")
    tmp.write_bytes(encode(obj))
    tmp.replace(file)


class Monitor:
    def __init__(self, folder, roots):
        self.folder = folder
        self.roots = roots
        self.cfg = folder / "settings.json"
        self.recovered = ""
        try:
            self.settings = metrics.settings(json.loads(self.cfg.read_bytes()))
        except FileNotFoundError:
            self.settings = metrics.settings({})
        except (OSError, ValueError, OverflowError):
            self.settings = metrics.settings({})
            self.recovered = "设置无法读取，暂用默认值。"
        self.alerts = Alerts(folder)
        self.quotas = []
        self.desktop = Desktop()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.force = False
        self.lock = threading.Lock()
        self.progress = None
        self.revision = 0
        self.data = None
        self.error = ""
        self.last = 0
        self.touch = time.monotonic()

    def status(self):
        with self.lock:
            return dict(
                rev=self.revision,
                progress=self.progress,
                last=self.last,
                error=self.error,
                warning=self.recovered or self.desktop.warning,
                notice=self.alerts.last,
                settings=self.settings,
                interval=INTERVAL,
            )

    def update(self, obj):
        values = metrics.settings(obj)
        with self.lock:
            save_json(self.cfg, values)
            self.settings = values
            self.recovered = ""
        self.wake.set()

    def on_progress(self, n, total, count):
        if total > 2 or not self.revision:
            self.progress = [n, total, count]

    def scan(self):
        idx = None
        try:
            while not self.stop.is_set():
                try:
                    if idx is None:
                        idx = logs.Index(self.roots, self.folder)
                    if self.force:
                        self.force = False
                        idx.files.clear()
                        idx.db.execute("DELETE FROM files")
                    changed = idx.scan(self.on_progress, self.stop.is_set)
                    if self.stop.is_set():
                        break
                    if changed or not self.revision or self.error:
                        sessions, samples, stats = idx.snapshot()
                        quotas = metrics.accounts(samples, sessions)
                        for s in sessions:
                            s.pop("_account", None)
                        payload = dict(
                            sessions=sessions,
                            stats=stats,
                            quotas=quotas,
                            quota=quotas[0] if quotas else None,
                            version="1.2.0",
                            rates=metrics.RATES,
                            roots=[str(p) for p in self.roots],
                            folder=str(self.folder),
                        )
                        data = gzip.compress(encode(payload), compresslevel=2)
                        with self.lock:
                            self.quotas = quotas
                            self.data = data
                            self.revision += 1
                    self.error = ""
                    self.last = int(time.time() * 1000)
                    try:
                        cfg = self.settings
                        notice = self.alerts.check(self.quotas, cfg, self.last)
                        if notice and cfg["notify"]:
                            self.desktop.notify(notice)
                    except OSError:
                        self.error = "提醒历史无法写入，已暂停通知。"
                except sqlite3.DatabaseError as e:
                    if idx:
                        idx.close()
                    idx = None
                    self.error = (
                        "索引数据库暂时不可用，稍后自动重试。" + type(e).__name__
                    )
                    if getattr(e, "sqlite_errorname", "") in (
                        "SQLITE_CORRUPT",
                        "SQLITE_NOTADB",
                    ):
                        path = self.folder / "usage.db"
                        try:
                            path.rename(
                                path.with_name(f"usage.bad-{time.time_ns()}.db")
                            )
                            self.recovered = "旧索引已隔离，已从原日志重建。"
                        except OSError:
                            pass
                except Exception as e:
                    self.error = "本轮扫描未完成，稍后自动重试。" + type(e).__name__
                    if idx:
                        idx.close()
                    idx = None
                finally:
                    self.progress = None
                self.wake.wait(INTERVAL)
                self.wake.clear()
        finally:
            if idx:
                idx.close()


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, body=b"", mime="application/json", packed=False):
        try:
            self.send_response(code)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; connect-src 'self'",
            )
            if packed:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass

    def route(self):
        if self.headers.get("Host") != self.server.host:
            return None
        if not self.path.startswith(self.server.prefix):
            return None
        origin = self.headers.get("Origin")
        if origin and origin != "http://" + self.server.host:
            return None
        return self.path[len(self.server.prefix) :].split("?")[0]

    def do_GET(self):
        m = self.server.mon
        path = self.route()
        if path is None:
            return self.reply(403)
        if path == "pulse":
            m.touch = time.monotonic()
            return self.reply(200, encode(m.status()))
        if path == "data":
            with m.lock:
                data = m.data
            if data is None:
                return self.reply(503)
            return self.reply(200, data, packed=True)
        if path in ASSETS:
            filename, mime = ASSETS[path]
            if not path:
                m.touch = time.monotonic()
            return self.reply(200, (WEB / filename).read_bytes(), mime)
        self.reply(404)

    def do_POST(self):
        path = self.route()
        if (
            not path
            or self.headers.get("X-Lens") != "1"
            or self.headers.get("Origin") != "http://" + self.server.host
        ):
            return self.reply(403)
        m = self.server.mon
        m.touch = time.monotonic()
        if path == "settings":
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 131072:
                    raise ValueError()
                m.update(json.loads(self.rfile.read(n)))
            except (TypeError, ValueError, OverflowError, RecursionError):
                return self.reply(400)
            except OSError:
                return self.reply(500)
        elif path in ("scan", "rebuild"):
            if path == "rebuild":
                m.force = True
            m.wake.set()
        elif path == "exit":
            m.stop.set()
            m.wake.set()
        else:
            return self.reply(404)
        self.reply(200, b"{}")


def get_lock(path):
    fp = path.open("a+b")
    fp.seek(0)
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fp.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fp, fcntl.LOCK_NB | fcntl.LOCK_EX)
    except OSError:
        fp.close()
        return None
    return fp


def launch():
    p = argparse.ArgumentParser()
    p.add_argument("--no-open", action="store_true")
    p.add_argument("--idle", type=int, default=240)
    p.add_argument("--data", type=Path)
    p.add_argument("--home", action="append", type=Path)
    p.add_argument("--ready", type=Path)
    p.add_argument(
        "extra", nargs="*", type=Path, help="Additional local Codex home folders"
    )
    opts = p.parse_args()
    base = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    roots = list(
        dict.fromkeys(
            i.expanduser().resolve() for i in (opts.home or [base]) + opts.extra
        )
    )
    folder = (
        opts.data
        or Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".cache") / "CodexLens"
    )
    if len(roots) > 1 and not opts.data:
        folder = folder / (
            "joined-" + hashlib.sha256(str(roots).encode()).hexdigest()[:12]
        )
    folder.mkdir(parents=True, exist_ok=True)
    lock = get_lock(folder / "instance.lock")
    ready = folder / "instance.json"
    if not lock:
        for _ in range(25):
            try:
                url = json.loads(ready.read_bytes())["url"]
                u = urlparse(url)
                if (
                    u.scheme == "http"
                    and u.hostname == "127.0.0.1"
                    and u.port
                    and not u.username
                ):
                    if not opts.no_open:
                        webbrowser.open(url)
                    if opts.ready:
                        save_json(opts.ready, {"url": url})
                    return
            except (ValueError, KeyError, OSError):
                pass
            time.sleep(0.1)
        raise OSError("instance busy")
    with lock, http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler) as srv:
        m = srv.mon = Monitor(folder, roots)
        srv.timeout = 0.4
        srv.prefix = "/" + secrets.token_urlsafe(24) + "/"
        srv.host = "127.0.0.1:" + str(srv.server_port)
        url = "http://" + srv.host + srv.prefix
        worker = threading.Thread(target=m.scan, daemon=True)
        worker.start()
        try:
            save_json(ready, {"url": url})
            if opts.ready:
                save_json(opts.ready, {"url": url})
            if sys.stdout:
                print(url, flush=True)
            if not opts.no_open:
                if os.name == "nt":
                    os.startfile(url)
                else:
                    webbrowser.open(url)
            while not m.stop.is_set():
                srv.handle_request()
                m.desktop.pump()
                if opts.idle > 0 and time.monotonic() - m.touch > opts.idle:
                    break
        finally:
            m.stop.set()
            m.wake.set()
            worker.join(10)
            m.desktop.close()
            ready.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        launch()
    except Exception as e:
        if sys.stderr:
            raise
        if os.name == "nt":
            import ctypes

            ctypes.windll.user32.MessageBoxW(
                None,
                "启动失败，请检查数据目录和默认浏览器。\n" + type(e).__name__,
                "Codex Lens",
                16,
            )
