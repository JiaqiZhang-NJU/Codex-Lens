"""Local backups and a manual, fixed-host version lookup. No updater or telemetry."""

from contextlib import closing
from datetime import datetime
import hashlib
import json
import re
import sqlite3
import urllib.request

from storage import SCHEMA, DDL
import metrics
import preferences

VERSION = "1.9.0"
SITE = "https://jqzhang.top/codex-lens/"
ID = r"\d{8}-\d{6}-\d{6}"
FILES = ("usage.db", "settings.json", "view.json")


def sha(path):
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest()


def dump(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf8"
    )
    tmp.replace(path)


def backups(folder):
    base = folder / "backups"
    if not base.is_dir() or base.is_symlink() or base.is_junction():
        return []
    result = []
    for d in sorted(base.iterdir(), reverse=True):
        if (
            not re.fullmatch(ID, d.name)
            or not d.is_dir()
            or d.is_symlink()
            or d.is_junction()
        ):
            continue
        try:
            meta = json.loads((d / "manifest.json").read_bytes())
            result.append(
                {
                    "id": d.name,
                    "version": meta["version"],
                    "auto": bool(meta.get("auto")),
                    "size": sum(
                        (d / f).stat().st_size for f in (*FILES, "manifest.json")
                    ),
                    "scheduled": bool(meta.get("scheduled")),
                    "period": meta.get("period", ""),
                    "imported": bool(meta.get("imported")),
                }
            )
        except (ValueError, KeyError, TypeError, OSError):
            continue
    return result


def backup(index, cfg, view, auto=False, period=""):
    folder = index.folder
    name = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    base = folder / "backups"
    if base.is_symlink() or base.is_junction():
        raise ValueError()
    directory = base / name
    directory.mkdir(parents=True)
    with closing(sqlite3.connect(directory / "usage.db")) as copy:
        index.db.backup(copy)
        # This optional table is rebuilt from calls when opening a restored backup.
        with copy:
            copy.execute("DROP TABLE IF EXISTS task_hours")
            copy.execute("DELETE FROM state WHERE k='taskCatalog'")
        if copy.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("database check")
    dump(directory / "settings.json", cfg)
    dump(directory / "view.json", view)
    hashes = {file: sha(directory / file) for file in FILES}
    dump(
        directory / "manifest.json",
        dict(
            version=VERSION,
            auto=auto,
            scheduled=bool(period),
            period=period,
            hashes=hashes,
        ),
    )
    return name


def files(folder, name):
    if not isinstance(name, str) or not re.fullmatch(ID, name):
        raise ValueError()
    path = folder / "backups" / name
    if path.resolve() != folder.resolve() / "backups" / name:
        raise ValueError()
    for f in (*FILES, "manifest.json"):
        if (path / f).is_symlink():
            raise ValueError()
    meta = json.loads((path / "manifest.json").read_bytes())
    if meta["hashes"] != {f: sha(path / f) for f in FILES}:
        raise ValueError("backup modified")
    cfg = metrics.settings(json.loads((path / "settings.json").read_bytes()))
    view = preferences.validate(json.loads((path / "view.json").read_bytes()))
    return path, cfg, view


def validate_db(src):
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(DDL)
        expected = {
            r[0]
            for r in reference.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        actual = {
            r[0]
            for r in src.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        if (
            actual != expected
            or src.execute(
                "SELECT 1 FROM sqlite_master WHERE lower(sql) LIKE '%virtual table%'"
            ).fetchone()
        ):
            raise ValueError("schema")
        if src.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
            raise ValueError("schema")
        if src.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("integrity")
        if src.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')"
        ).fetchone():
            raise ValueError("schema")
        for t in ("sources", "threads", "hourly", "calls", "samples", "state"):
            columns = list(src.execute("PRAGMA table_info(" + t + ")"))
            if not columns or columns != list(
                reference.execute("PRAGMA table_info(" + t + ")")
            ):
                raise ValueError("schema")


def install(index, path):
    with closing(
        sqlite3.connect((path / "usage.db").resolve().as_uri() + "?mode=ro", uri=True)
    ) as src:
        src.execute("PRAGMA trusted_schema=OFF")
        validate_db(src)
        src.backup(index.db)
        with index.db:
            index.db.execute("INSERT OR REPLACE INTO state VALUES ('restored','1')")


def restore(index, name, cfg, view):
    path, new_cfg, new_view = files(index.folder, name)
    # Restoring old statistics never changes whether a process stays running.
    new_cfg["background"] = cfg["background"]
    for k in (
        "schedule",
        "retention",
        "copies",
        "maxMiB",
        "notify",
        "anonymousExport",
        "hideNames",
        "privateMode",
        "exportColumns",
    ):
        new_cfg[k] = cfg[k]
    safety = backup(index, cfg, view, True)
    try:
        install(index, path)
        dump(index.folder / "settings.json", new_cfg)
        dump(index.folder / "view.json", new_view)
    except Exception:
        install(index, index.folder / "backups" / safety)
        dump(index.folder / "settings.json", cfg)
        dump(index.folder / "view.json", view)
        raise
    return new_cfg, new_view, safety


class Direct(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def check_version():
    url = SITE + "version.json"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "CodexLens/ManualCheck", "Cache-Control": "no-cache"},
    )
    opener = urllib.request.build_opener(Direct)
    with opener.open(req, timeout=12) as response:
        data = json.loads(response.read(8192))
    version = data["version"]
    if not isinstance(version, str) or not re.fullmatch(
        r"\d{1,4}\.\d{1,4}\.\d{1,4}", version
    ):
        raise ValueError()
    return dict(
        version=version,
        available=tuple(map(int, version.split(".")))
        > tuple(map(int, VERSION.split("."))),
        url=SITE,
    )
