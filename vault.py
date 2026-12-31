"""Local-only portable snapshots. Import never installs a database without confirmation."""

from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile

import maintenance as m

LIMIT = 2 * 1024**3


def folder_for(root):
    base = root / "backups"
    if base.is_symlink() or base.is_junction():
        raise ValueError("directory")
    base.mkdir(exist_ok=True)
    return base


def checked(folder, name):
    path, _, _ = m.files(folder, name)
    with closing(
        sqlite3.connect(
            (path / "usage.db").resolve().as_uri() + "?mode=ro&immutable=1", uri=True
        )
    ) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        m.validate_db(db)
    return path


def export(folder, name, dest):
    path = checked(folder, name)
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=2) as archive:
        for file in (*m.FILES, "manifest.json"):
            archive.write(path / file, file)


def load(folder, fp):
    base = folder_for(folder)
    name = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    with tempfile.TemporaryDirectory(dir=base) as td:
        staging = Path(td)
        path = staging / "backups" / name
        path.mkdir(parents=True)
        with zipfile.ZipFile(fp) as archive:
            if sorted(archive.namelist()) != sorted((*m.FILES, "manifest.json")):
                raise ValueError("Unexpected archive layout")
            total = sum(x.file_size for x in archive.infolist())
            if total > LIMIT or shutil.disk_usage(base).free < total + 16 * 1024**2:
                raise ValueError("size")
            for obj in archive.infolist():
                if obj.filename != "usage.db" and obj.file_size > 8 * 1024**2:
                    raise ValueError()
                with archive.open(obj) as src, (path / obj.filename).open("xb") as out:
                    shutil.copyfileobj(src, out, 1024**2)
        meta = json.loads((path / "manifest.json").read_bytes())
        if not isinstance(meta, dict) or not isinstance(meta.get("version"), str):
            raise ValueError()
        meta.update(auto=False, scheduled=False, imported=True)
        m.dump(path / "manifest.json", meta)
        # Validate hashes, settings, database schema and integrity under a disposable root.
        checked(staging, name)
        path.rename(base / name)
    return name


def remove(folder, name, scheduled_only=False):
    path, _, _ = m.files(folder, name)
    if set(p.name for p in path.iterdir()) != set((*m.FILES, "manifest.json")):
        raise ValueError("unknown file")
    meta = json.loads((path / "manifest.json").read_bytes())
    if scheduled_only and not meta.get("scheduled"):
        raise ValueError()
    for p in path.iterdir():
        p.unlink()
    path.rmdir()


def scheduled(index, cfg, view, now=None):
    mode = cfg["schedule"]
    if mode == "off":
        return ""
    now = now or datetime.now()
    period = now.strftime("%Y-%m-%d" if mode == "daily" else "%G-W%V")
    existing = [x for x in m.backups(index.folder) if x["scheduled"]]
    if any(x["period"] == period for x in existing):
        return ""
    cap = cfg["maxMiB"] * 1024**2
    need = (
        index.db.execute("PRAGMA page_count").fetchone()[0]
        * index.db.execute("PRAGMA page_size").fetchone()[0]
    )
    if need > cap or need + 16 * 1024**2 > shutil.disk_usage(index.folder).free:
        return "自动备份空间不足，请调整容量上限或释放磁盘空间。"
    m.backup(index, cfg, view, auto=True, period=period)
    total = 0
    for i, row in enumerate(x for x in m.backups(index.folder) if x["scheduled"]):
        total += row["size"]
        if i and (i >= cfg["copies"] or total > cap):
            remove(index.folder, row["id"], True)
    return ""
