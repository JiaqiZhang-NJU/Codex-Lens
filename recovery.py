"""Validate a rebuilt or restored ledger in isolation before installing it."""

from contextlib import closing
import hashlib
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

import maintenance
import tasks
import logs
import ledger
import storage
import vault


def summary(idx, cfg=None):
    links = tasks.lineage(idx.db)
    notes = (cfg or {}).get("taskNotes", {})

    def identity(sid, turn):
        k = tasks.key(*links.get((sid, turn), ((sid, turn), False))[0])
        return notes.get(k, {}).get("into") or k

    total_tasks = len(
        {
            identity(sid, turn)
            for sid, turn in idx.db.execute(
                "SELECT DISTINCT sid,turn FROM task_hours WHERE turn<>''"
            )
        }
    )
    rows, total = idx.db.execute(
        "SELECT count(*),coalesce(sum(i+o),0) FROM calls WHERE hidden=0"
    ).fetchone()
    return dict(
        rows=rows,
        total=total,
        tasks=total_tasks,
        sessions=idx.db.execute("SELECT count(*) FROM threads WHERE n>0").fetchone()[0],
        samples=idx.db.execute(
            "SELECT count(*) FROM samples WHERE hidden=0"
        ).fetchone()[0],
    )


def free_space(folder, need):
    if shutil.disk_usage(folder).free < need + 32 * 1024**2:
        raise OSError("Not enough workspace")


def drill(folder, name):
    """Materialize a private copy with rebuilt task tables. No source scan or settings writes."""
    source = vault.checked(folder, name) / "usage.db"
    _, cfg, _ = maintenance.files(folder, name)
    free_space(folder, 2 * source.stat().st_size)
    with TemporaryDirectory(dir=folder, prefix="drill-") as td:
        tmp = Path(td)
        shutil.copyfile(source, tmp / "usage.db")
        with closing(storage.Index([], tmp)) as candidate:
            if candidate.migrate:
                raise ValueError("Unsupported backup format")
            result = ledger.health(candidate)
            return dict(result, restored=summary(candidate, cfg))


def single(candidate, key, stop):
    paths = logs.discover(candidate.roots)
    path = next((p for p in paths if source_id(p) == key), None)
    if path is None or candidate.reset:
        raise ValueError("Unknown or offline source")
    dirty = {}
    candidate.failures.pop(path, None)
    with candidate.db:
        try:
            candidate.ingest(
                path, paths[path], candidate.files.get(path), dirty, force=True
            )
        except (OSError, storage.zstandard.ZstdError) as ex:
            candidate.failures[path] = type(ex).__name__
        if stop():
            raise InterruptedError()
        if dirty:
            candidate.refresh(dirty)
            candidate.db.execute("DELETE FROM state WHERE k='quotas'")
        candidate.errors = {
            p.name + " (" + str(i + 1) + ")": e
            for i, (p, e) in enumerate(candidate.failures.items())
        }
        candidate.count = len(candidate.files)
        candidate.retained = sum(
            bool(s.get("keptAt")) for s in candidate.files.values()
        )


def by_session(idx):
    return {
        sid: (n, total)
        for sid, n, total in idx.db.execute(
            "SELECT sid,count(*),sum(i+o) FROM calls WHERE hidden=0 GROUP BY sid"
        )
    }


def rebuild(idx, action, progress, stop, cfg=None, key=None):
    """SQLite online backup keeps the receiving DB atomic and works with open readers."""
    before = summary(idx, cfg)
    counts = by_session(idx)
    size = (
        idx.db.execute("PRAGMA page_count").fetchone()[0]
        * idx.db.execute("PRAGMA page_size").fetchone()[0]
    )
    free_space(idx.folder, 3 * size)
    with TemporaryDirectory(dir=idx.folder, prefix="rebuild-") as td:
        temp = Path(td)
        with closing(sqlite3.connect(temp / "usage.db")) as db:
            idx.db.backup(db)
        with closing(storage.Index(idx.roots, temp)) as candidate:
            candidate.retention = idx.retention
            selective = action == "retrySource"
            if selective:
                candidate.failures = idx.failures.copy()
                candidate.titles = idx.titles
                candidate.title_stat = idx.title_stat
                candidate.offline = idx.offline
                single(candidate, key, stop)
            else:
                candidate.clear()
                try:
                    candidate.scan(progress, stop)
                except OSError:
                    # Offline directories must not be mistaken for empty ones.
                    candidate.offline = {
                        p.parent
                        for p in idx.files
                        if not p.parent.is_dir() and not idx.files[p].get("keptAt")
                    }
                    if not candidate.offline:
                        raise
            if stop():
                raise InterruptedError()
            status = ledger.health(candidate)
            after = summary(candidate, cfg)
            now = by_session(candidate)
            loss = any(
                after[k] < before[k] for k in ("rows", "total", "samples")
            ) or any(
                now.get(sid, (0, 0))[0] < n or now.get(sid, (0, 0))[1] < total
                for sid, (n, total) in counts.items()
            )
            if selective:
                status["ok"] = status["consistent"] and not any(
                    source_id(p) == key for p in candidate.failures
                )
            result = dict(
                status, before=before, after=after, installed=False, loss=loss
            )
            if not status["ok"] or loss:
                result["ok"] = False
                idx.errors = candidate.errors
                idx.failures = candidate.failures
                idx.offline = candidate.offline
                return result
            if action == "clear":
                candidate.db.execute("VACUUM")
            if stop():
                raise InterruptedError()

            def guard(status, remaining, total):
                if remaining and stop():
                    raise InterruptedError()

            candidate.db.backup(idx.db, pages=256, progress=guard)
            # Refresh the in-memory cursors only after the online copy committed.
            for field in (
                "files",
                "titles",
                "title_stat",
                "errors",
                "offline",
                "count",
                "retained",
                "failures",
            ):
                setattr(idx, field, getattr(candidate, field))
            idx.reset = idx.migrate = False
            result["installed"] = True
            return result


def source_id(path):
    return hashlib.sha256(str(path).encode()).hexdigest()


def sources(idx, private):
    issues = []
    rows = []
    for i, p in enumerate(sorted(set(idx.files) | set(idx.failures), key=str), 1):
        s = idx.files.get(p, {})
        offline = any(p.is_relative_to(root) for root in idx.offline)
        failed = idx.failures.get(p, "")
        state = (
            "不可读"
            if failed
            else "目录离线"
            if offline
            else "已导入"
            if s.get("imported")
            else "保留中"
            if s.get("keptAt")
            else "解析异常"
            if s.get("bad")
            else "正常"
        )
        entry = dict(
            id=source_id(p),
            name="来源 " + str(i)
            if private
            else (s.get("project") or p.name)
            if s.get("keptAt")
            else str(p),
            state=state,
            error=failed,
            n=s.get("n", 0),
            bad=s.get("bad", 0),
            stored=bool(s.get("keptAt")),
            available=not offline and not s.get("keptAt"),
        )
        (issues if failed or offline or entry["bad"] else rows).append(entry)
    return dict(items=issues + rows, issues=len(issues))
