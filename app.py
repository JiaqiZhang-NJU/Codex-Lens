"""Codex Lens desktop entry point. No public listeners, telemetry or remote assets."""

from __future__ import annotations
import argparse
from datetime import date
from concurrent.futures import Future
from queue import SimpleQueue, Empty
import maintenance
import vault
import recovery
import ledger
import zipfile
import gzip
import hashlib
import http.server
import json
import io
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import tempfile
import shutil
from snapshots import Snapshots, Expired
import threading
import time
import webbrowser
from urllib.parse import urlparse

import storage
import spending
import digest
from watch import Watch
import preferences
from transfer import Pages
import metrics
from alerts import Alerts
from desktop import Desktop, startup

WEB = Path(__file__).parent / "web"
ASSETS = {
    "": ("index.html", "text/html"),
    "main.css": ("main.css", "text/css"),
    "discretion.js": ("discretion.js", "text/javascript"),
    "sealed.js": ("sealed.js", "text/javascript"),
    "ledger.js": ("ledger.js", "text/javascript"),
    "share.js": ("share.js", "text/javascript"),
    "recap.js": ("recap.js", "text/javascript"),
    "controls.js": ("controls.js", "text/javascript"),
    "evidence.js": ("evidence.js", "text/javascript"),
    "personal.js": ("personal.js", "text/javascript"),
    "tasks.js": ("tasks.js", "text/javascript"),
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


class Conflict(Exception):
    pass


class Monitor:
    def __init__(self, folder, roots):
        self.folder = folder
        self.roots = roots
        self.cfg = folder / "settings.json"
        self.audit = folder / "maintenance.json"
        try:
            self.recent = json.loads(self.audit.read_bytes())[:8]
            if not isinstance(self.recent, list) or not all(
                isinstance(x, dict) for x in self.recent
            ):
                self.recent = []
        except (ValueError, TypeError, OSError):
            self.recent = []
        self.recovered = ""
        try:
            self.settings = metrics.settings(json.loads(self.cfg.read_bytes()))
        except FileNotFoundError:
            self.settings = metrics.settings({})
        except (OSError, ValueError, OverflowError):
            self.settings = metrics.settings({})
            self.recovered = "设置无法读取，暂用默认值。"
        self.prefs = folder / "view.json"
        self.pages = Pages()
        self.snapshots = Snapshots()
        self.titles = {}
        self.paths = {}
        try:
            self.view = preferences.validate(json.loads(self.prefs.read_bytes()))
        except (ValueError, TypeError, OSError):
            self.view = preferences.validate({})
        self.alerts = Alerts(folder)
        self.budget_stamp = None
        self.spending = []
        self.quotas = []
        self.desktop = Desktop()
        self.startup = None
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.settings_version = 1
        self.commands = SimpleQueue()
        self.lock = threading.Lock()
        self.progress = None
        self.revision = 0
        self.data = None
        self.offline = 0
        self.backup_warning = ""
        self.due = 0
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
                warning=" ".join(
                    x
                    for x in (
                        self.recovered,
                        self.desktop.warning,
                        self.backup_warning,
                        (
                            f"{self.offline} 个日志目录离线，显示上次读取的统计。请重新连接后同步。"
                            if self.offline
                            else ""
                        ),
                    )
                    if x
                ),
                notice=self.alerts.last,
                startup=self.startup,
                tray=self.desktop.icon is not None,
                settings=self.settings,
                settingsVersion=self.settings_version,
                interval=INTERVAL,
            )

    def update(self, obj):
        values = metrics.settings(obj)
        with self.lock:
            save_json(self.cfg, values)
            self.settings = values
            self.settings_version += 1
            self.recovered = ""
            self.due = 0
        self.wake.set()

    def patch_settings(self, body):
        changes, before, version = body["changes"], body["before"], body["version"]
        if (
            not isinstance(changes, dict)
            or not isinstance(before, dict)
            or type(version) is not int
            or changes.keys() != before.keys()
        ):
            raise ValueError()
        with self.lock:
            if version < 1 or version > self.settings_version:
                raise Conflict()
            if not changes.keys() <= self.settings.keys():
                raise ValueError("unknown field")
            if any(
                self.settings[k] != before[k] and self.settings[k] != v
                for k, v in changes.items()
            ):
                raise Conflict()
            values = metrics.settings({**self.settings, **changes})
            save_json(self.cfg, values)
            self.settings = values
            self.settings_version += 1
            self.recovered = ""
            self.due = 0
            result = dict(settings=values, settingsVersion=self.settings_version)
        self.wake.set()
        return result

    def on_progress(self, n, total, count):
        if total > 2 or not self.revision:
            self.progress = [n, total, count]

    def maintain(self, name, body):
        work = Future()
        self.commands.put((name, body, work))
        self.wake.set()
        return work.result(timeout=600)

    def scan(self):
        idx = None
        last_report_day = None
        watch = Watch(self.roots)
        watch.arm()
        manual = True
        try:
            while not self.stop.is_set():
                work = None
                task = ""
                response = {}
                try:
                    if idx is None:
                        idx = storage.Index(self.roots, self.folder)
                    try:
                        task, body, work = self.commands.get_nowait()
                    except Empty:
                        pass
                    staging = task in ("clear", "repair", "rebuild", "retrySource")
                    modifying = task in ("restore", "merge", "discard")
                    before = recovery.summary(idx, self.settings) if modifying else None
                    self.snapshots.sweep(clear=staging or modifying)
                    if task == "drill":
                        response = recovery.drill(self.folder, body.get("id"))
                    if task == "sources":
                        response = recovery.sources(idx, self.settings["hideNames"])
                    if task in ("merge", "discard"):
                        self.pages.clear()
                        manual = True
                    if task == "vault":
                        entries = maintenance.backups(self.folder)
                        response = dict(
                            history=ledger.history(idx),
                            recent=self.recent,
                            reclaim=idx.db.execute("PRAGMA freelist_count").fetchone()[
                                0
                            ]
                            * idx.db.execute("PRAGMA page_size").fetchone()[0],
                            problems=recovery.sources(idx, True)["issues"],
                            backups=entries,
                            db=idx.db.execute("PRAGMA page_count").fetchone()[0]
                            * idx.db.execute("PRAGMA page_size").fetchone()[0],
                            wal=sum(
                                f.stat().st_size
                                for f in self.folder.glob("usage.db-wal")
                            ),
                            free=shutil.disk_usage(self.folder).free,
                            backupSize=sum(r["size"] for r in entries),
                        )
                    if task == "health":
                        response = ledger.health(idx)
                    if task == "forgetBackup":
                        vault.remove(self.folder, body.get("id"))
                    if task == "merge":
                        response = ledger.merge(
                            idx, body.get("id"), self.settings, self.view
                        )
                    if task == "discard":
                        safety = maintenance.backup(
                            idx, self.settings, self.view, auto=True
                        )
                        response = dict(
                            ledger.discard(idx, body.get("id")), safety=safety
                        )
                    if staging:
                        recovery.free_space(
                            self.folder,
                            4
                            * idx.db.execute("PRAGMA page_count").fetchone()[0]
                            * idx.db.execute("PRAGMA page_size").fetchone()[0],
                        )
                        response = {
                            "safety": maintenance.backup(
                                idx, self.settings, self.view, auto=True
                            )
                        }
                        manual = True
                    if task == "backup":
                        response = {
                            "id": maintenance.backup(idx, self.settings, self.view)
                        }
                    if task == "restore":
                        with self.lock:
                            self.settings, self.view, safety = maintenance.restore(
                                idx, body.get("id"), self.settings, self.view
                            )
                            self.settings_version += 1
                        response = {"safety": safety}
                        self.pages.clear()
                        idx.close()
                        idx = storage.Index(self.roots, self.folder)
                        manual = True
                    idx.retention = self.settings["retention"]
                    changed = False
                    if staging:
                        self.pages.clear()
                        response.update(
                            recovery.rebuild(
                                idx,
                                task,
                                self.on_progress,
                                self.stop.is_set,
                                self.settings,
                                body.get("id"),
                            )
                        )
                        self.offline = len(idx.offline)
                        changed = True
                        if response["installed"]:
                            watch.scanned(idx)
                    elif (
                        manual
                        or idx.reset
                        or idx.errors
                        or self.error
                        or watch.changed()
                    ):
                        changed = idx.scan(self.on_progress, self.stop.is_set)
                        watch.scanned(idx)
                        self.offline = len(idx.offline)
                    if self.stop.is_set():
                        break
                    if modifying:
                        response.update(
                            before=before,
                            after=recovery.summary(idx, self.settings),
                            installed=True,
                        )
                    if staging or modifying:
                        self.recent = (
                            [dict(action=task, at=int(time.time() * 1000), **response)]
                            + self.recent
                        )[:8]
                        save_json(self.audit, self.recent)
                    today = date.today()
                    if (
                        changed
                        or last_report_day != today
                        or not self.revision
                        or self.error
                        or task in ("restore", "merge", "discard")
                    ):
                        stats = idx.stats()
                        quotas = idx.quotas()
                        compact = [
                            dict(
                                time=q["time"],
                                account=q["account"],
                                plan=q["plan"],
                                windows=[
                                    {
                                        k: w[k]
                                        for k in (
                                            "minutes",
                                            "reset",
                                            "used",
                                            "invalid",
                                            "time",
                                        )
                                        if k in w
                                    }
                                    for w in q["windows"]
                                ],
                            )
                            for q in quotas
                        ]
                        payload = dict(
                            stats=stats,
                            recaps=digest.recent(idx.db, today),
                            quotas=compact,
                            version=maintenance.VERSION,
                            rates=metrics.RATES,
                            roots=[str(p) for p in self.roots],
                            folder=str(self.folder),
                        )
                        data = gzip.compress(encode(payload), compresslevel=2)
                        with self.lock:
                            self.titles = idx.titles
                            self.paths = {
                                storage.project_key(s["project"]): s["project"]
                                for s in idx.files.values()
                                if s["project"]
                            }
                            self.quotas = quotas
                            self.data = data
                            last_report_day = today
                            self.revision += 1
                    if time.monotonic() >= self.due:
                        self.due = time.monotonic() + 60
                        try:
                            self.backup_warning = vault.scheduled(
                                idx, self.settings, self.view
                            )
                        except (OSError, sqlite3.DatabaseError, ValueError):
                            self.backup_warning = (
                                "无法完成定期备份，请检查备份目录和可用空间。"
                            )
                    self.error = ""
                    self.last = int(time.time() * 1000)
                    try:
                        cfg = self.settings
                        budget_stamp = (
                            self.revision,
                            self.settings_version,
                            spending.periods(self.last)[0],
                        )
                        if budget_stamp != self.budget_stamp:
                            self.spending = spending.read(
                                self.folder, cfg, self.titles, self.paths, self.last
                            )
                            self.budget_stamp = budget_stamp
                        notice = self.alerts.check(
                            self.quotas, cfg, self.last, self.spending
                        )
                        if notice and cfg["notify"]:
                            self.desktop.notify(notice)
                    except OSError:
                        self.error = "提醒历史无法写入，已暂停通知。"
                    if work:
                        work.set_result(response)
                except sqlite3.DatabaseError as e:
                    if idx:
                        idx.close()
                    idx = None
                    self.error = (
                        "索引数据库暂时不可用，稍后自动重试。" + type(e).__name__
                    )
                    if not work and getattr(e, "sqlite_errorname", "") in (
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
                    self.error = (
                        "本地维护操作未完成，已保留原始日志。"
                        if work
                        else "本轮扫描未完成，稍后自动重试。"
                    ) + type(e).__name__
                    if idx:
                        idx.close()
                    idx = None
                finally:
                    if work and not work.done():
                        work.set_exception(ValueError("maintenance"))
                    self.progress = None
                manual = not self.commands.empty() or self.wake.wait(INTERVAL)
                self.wake.clear()
        finally:
            self.snapshots.sweep(clear=True)
            watch.close()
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
        if path == "backups":
            return self.reply(200, encode(maintenance.backups(m.folder)))
        if path == "view":
            return self.reply(200, encode(m.view))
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
        if path in ("importZip", "exportZip"):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= vault.LIMIT or (path == "exportZip" and n > 1024):
                    return self.reply(400)
                with tempfile.TemporaryFile(dir=m.folder) as tmp:
                    if path == "importZip":
                        while n:
                            buf = self.rfile.read(min(n, 1024**2))
                            if not buf:
                                raise ValueError()
                            tmp.write(buf)
                            n -= len(buf)
                        tmp.seek(0)
                        return self.reply(
                            200, encode(dict(id=vault.load(m.folder, tmp)))
                        )
                    name = json.loads(self.rfile.read(n))["id"]
                    vault.export(m.folder, name, tmp)
                    self.send_response(200)
                    self.send_header("Content-Type", "application/zip")
                    self.send_header("Cache-Control", "no-store")
                    self.send_header(
                        "Content-Disposition",
                        'attachment; filename="CodexLens-' + name + '.zip"',
                    )
                    self.send_header("Content-Length", str(tmp.tell()))
                    self.end_headers()
                    tmp.seek(0)
                    shutil.copyfileobj(tmp, self.wfile)
                    return
            except (
                OSError,
                ValueError,
                TypeError,
                KeyError,
                sqlite3.Error,
                zipfile.BadZipFile,
                RuntimeError,
                EOFError,
                OverflowError,
            ):
                return self.reply(400)
        if path == "update":
            try:
                return self.reply(200, encode(maintenance.check_version()))
            except Exception:
                return self.reply(502)
        if path in (
            "query",
            "detail",
            "options",
            "forget",
            "vault",
            "health",
            "merge",
            "discard",
            "repair",
            "rebuild",
            "forgetBackup",
            "sources",
            "drill",
            "retrySource",
            "csv",
            "view",
            "backup",
            "restore",
            "clear",
        ):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 131072:
                    raise ValueError()
                body = json.loads(self.rfile.read(n))
                if not isinstance(body, dict):
                    raise ValueError()
                if path in (
                    "backup",
                    "restore",
                    "clear",
                    "vault",
                    "health",
                    "merge",
                    "discard",
                    "repair",
                    "rebuild",
                    "forgetBackup",
                    "sources",
                    "drill",
                    "retrySource",
                ):
                    return self.reply(200, encode(m.maintain(path, body)))
                if path == "view":
                    values = preferences.validate(body)
                    with m.lock:
                        if m.view != values:
                            save_json(m.prefs, values)
                            m.view = values
                    return self.reply(200, b"{}")
                if path == "forget":
                    m.snapshots.release(body.get("snapshot"))
                    return self.reply(200, b"{}")
                with m.snapshots.reader(m, path, body) as q:
                    if path == "csv":
                        with tempfile.SpooledTemporaryFile(
                            max_size=1024 * 1024,
                            mode="w+b",
                            dir=m.folder,
                        ) as fp:
                            writer = io.TextIOWrapper(fp, encoding="utf8", newline="")
                            with m.lock:
                                policy = m.settings
                            count = q.csv(
                                writer, policy, preview=body.get("preview") is True
                            )
                            with m.lock:
                                if m.settings["exportColumns"] != policy[
                                    "exportColumns"
                                ] or any(
                                    m.settings[k] and not policy[k]
                                    for k in ("hideNames", "anonymousExport")
                                ):
                                    writer.detach()
                                    raise Expired()
                            writer.flush()
                            writer.detach()
                            size = fp.tell()
                            fp.seek(0)
                            self.send_response(200)
                            self.send_header("X-Count", str(count))
                            self.send_header("Content-Type", "text/csv; charset=utf-8")
                            self.send_header(
                                "Content-Disposition",
                                'attachment; filename="Codex-Lens.csv"',
                            )
                            self.send_header("Cache-Control", "no-store")
                            self.send_header("Content-Length", str(size))
                            self.end_headers()
                            shutil.copyfileobj(fp, self.wfile)
                        return
                    result = getattr(q, path)()
                    if path == "query":
                        if q.route == "quota":
                            account = q.filters.get("account")
                            result["quota"] = next(
                                (
                                    x
                                    for x in m.quotas
                                    if not account
                                    or (x["account"] or "anonymous") == account
                                ),
                                None,
                            )
                        result = m.pages.response(
                            result, body.get("previous"), body.get("client")
                        )
                    return self.reply(
                        200, gzip.compress(encode(result), compresslevel=2), packed=True
                    )
            except Expired:
                return self.reply(409)
            except (KeyError, ValueError, TypeError, OverflowError, RecursionError):
                return self.reply(400)
            except (OSError, sqlite3.DatabaseError):
                return self.reply(503)
        if path == "startup":
            if m.startup is None:
                return self.reply(403)
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 128:
                    raise ValueError()
                enabled = json.loads(self.rfile.read(n))["enabled"]
                if not isinstance(enabled, bool):
                    raise ValueError()
                m.startup = startup(enabled)
                return self.reply(200, encode({"enabled": m.startup}))
            except (KeyError, TypeError, ValueError):
                return self.reply(400)
            except OSError:
                return self.reply(500)
        if path in ("settings", "settingsPatch"):
            try:
                n = int(self.headers.get("Content-Length", "0"))
                if not 0 < n <= 4194304:
                    raise ValueError()
                payload = json.loads(self.rfile.read(n))
                if path == "settingsPatch":
                    return self.reply(200, encode(m.patch_settings(payload)))
                m.update(payload)
            except Conflict:
                return self.reply(409)
            except (TypeError, KeyError, ValueError, OverflowError, RecursionError):
                return self.reply(400)
            except OSError:
                return self.reply(500)
        elif path == "scan":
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
    p.add_argument("--background", action="store_true")
    p.add_argument("--tray", action="store_true")
    p.add_argument("--idle", type=int, default=240)
    p.add_argument("--data", type=Path)
    p.add_argument("--home", action="append", type=Path)
    p.add_argument("--ready", type=Path)
    p.add_argument(
        "extra", nargs="*", type=Path, help="Additional local Codex home folders"
    )
    opts = p.parse_args()
    if opts.background:
        opts.no_open = True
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
        if (
            os.name == "nt"
            and getattr(sys, "frozen", False)
            and not (opts.home or opts.data or opts.extra)
        ):
            try:
                m.startup = startup()
            except OSError:
                m.startup = None
        if opts.background:
            m.settings["background"] = True
        m.desktop.keep = os.name == "nt" and (
            not opts.no_open or opts.background or opts.tray
        )
        srv.timeout = 0.18 if m.desktop.keep else 0.4
        srv.prefix = "/" + secrets.token_urlsafe(24) + "/"
        srv.host = "127.0.0.1:" + str(srv.server_port)
        url = "http://" + srv.host + srv.prefix

        def action(name):
            if name in ("open", "quota"):
                try:
                    m.touch = time.monotonic()
                    os.startfile(url + ("#quota" if name == "quota" else ""))
                except OSError:
                    m.recovered = "默认浏览器启动失败。"
            elif name == "scan":
                m.wake.set()
            elif name == "exit":
                m.stop.set()
                m.wake.set()

        m.desktop.callback = action
        m.desktop.pump()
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
                m.desktop.pump(m.quotas)
                if (
                    opts.idle > 0
                    and not m.settings["background"]
                    and time.monotonic() - m.touch > opts.idle
                ):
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
