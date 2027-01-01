import sqlite3
from contextlib import closing
import json
import time
import hashlib
from storage import FIELDS, dumps, values
import maintenance
from vault import checked


def history(idx):
    rows = []
    for path, s in idx.files.items():
        if not s.get("keptAt"):
            continue
        rows.append(
            dict(
                key=hashlib.sha256((str(path) + str(s["keptAt"])).encode()).hexdigest(),
                sid=s["sid"],
                project=s["project"],
                saved=s["keptAt"],
                n=s["n"],
                imported=bool(s.get("imported")),
            )
        )
    return sorted(rows, key=lambda row: -row["saved"])


def discard(idx, key):
    name = next(
        (
            p
            for p, s in idx.files.items()
            if s.get("keptAt")
            and hashlib.sha256((str(p) + str(s["keptAt"])).encode()).hexdigest() == key
        ),
        None,
    )
    if name is None:
        raise ValueError("No longer offline")
    s = idx.files[name]
    if name.is_file():
        raise ValueError("Reconnected")
    with idx.db:
        idx.db.execute("PRAGMA secure_delete=ON")
        idx.remove(s["fid"])
        idx.files.pop(name)
        idx.refresh({s["sid"]: None})
        idx.db.execute("DELETE FROM state WHERE k='quotas'")
    idx.db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return {"removed": s["n"]}


def health(idx):
    db = idx.db
    a = db.execute(
        "SELECT count(*),coalesce(sum(i+o),0) FROM calls WHERE hidden=0"
    ).fetchone()
    b = db.execute(
        "SELECT coalesce(sum(n),0),coalesce(sum(i+o),0) FROM hourly"
    ).fetchone()
    c = db.execute("SELECT coalesce(sum(n),0) FROM threads").fetchone()[0]
    tasks = db.execute(
        "SELECT coalesce(sum(n),0),coalesce(sum(i+o),0) FROM task_hours"
    ).fetchone()
    integrity = db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    return dict(
        ok=integrity
        and a == b == tasks
        and a[0] == c
        and not (idx.errors or idx.offline),
        consistent=integrity and a == b == tasks and a[0] == c,
        errors=len(idx.errors),
        offline=len(idx.offline),
        integrity=integrity,
        rows=a[0],
        total=a[1],
        hourly=b[1],
        tasks=tasks[1],
        sessions=c,
    )


def merge(idx, name, cfg, view):
    path = checked(idx.folder, name)
    before = idx.stats()["records"]
    safety = maintenance.backup(idx, cfg, view, auto=True)
    dirty = {}
    with (
        closing(
            sqlite3.connect(
                (path / "usage.db").resolve().as_uri() + "?mode=ro&immutable=1",
                uri=True,
            )
        ) as src,
        idx.db as db,
    ):
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("PRAGMA query_only=ON")
        for old, meta in src.execute("SELECT fid,metadata FROM sources"):
            s = json.loads(meta)
            sid = s["sid"]
            if not isinstance(sid, str) or not sid or len(sid) > 200:
                raise ValueError("session")
            key = hashlib.sha256(
                (
                    str(sid)
                    + dumps([s.get(k) for k in ["marker", "n", "mtime", "size"]])
                    + str(old)
                    + name
                ).encode()
            ).hexdigest()
            label = idx.folder / "imported" / key
            if label in idx.files:
                continue
            # Stage only rows missing from this session, keeping conflicts visible to normal reconciliation.
            db.execute(
                "CREATE TEMP TABLE IF NOT EXISTS existing(t,turn,i,c,w,o,q,PRIMARY KEY(t,turn,i,c,w,o,q)) WITHOUT ROWID"
            )
            db.execute("DELETE FROM existing")
            db.execute(
                "INSERT OR IGNORE INTO existing SELECT t,turn,i,c,w,o,q FROM calls WHERE sid=?",
                (sid,),
            )
            fid = db.execute(
                "INSERT INTO sources(path,metadata) VALUES(?, '')", (str(label),)
            ).lastrowid

            def records():
                for row in src.execute(
                    "SELECT "
                    + FIELDS
                    + ",sig FROM calls WHERE fid=? AND sid=? AND hidden=0 ORDER BY rowid",
                    (old, sid),
                ):
                    item = (row[0], row[9], *row[4:9])
                    if not db.execute(
                        "SELECT 1 FROM existing WHERE (t,turn,i,c,w,o,q)=(?,?,?,?,?,?,?)",
                        item,
                    ).fetchone():
                        yield values(fid, s, row)

            db.executemany(
                """INSERT INTO calls(fid,sid,t,model,effort,tier,i,c,w,o,q,turn,derived,provider,account,billing,path,sig,project,slot,d,m,factor,output_factor,priority)
                              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                records(),
            )
            n = db.execute("SELECT count(*) FROM calls WHERE fid=?", (fid,)).fetchone()[
                0
            ]
            seen = set(
                db.execute(
                    "SELECT t,plan,windows,sig,account FROM samples WHERE sid=?", (sid,)
                )
            )
            samples = [
                (fid, sid, *r)
                for r in src.execute(
                    "SELECT t,plan,windows,sig,account FROM samples WHERE fid=? AND sid=? AND hidden=0",
                    (old, sid),
                )
                if r not in seen
            ]
            if not n and not samples:
                idx.remove(fid)
                continue
            db.executemany(
                "INSERT INTO samples(fid,sid,t,plan,windows,sig,account) VALUES(?,?,?,?,?,?,?)",
                samples,
            )
            s.update(fid=fid, n=n, imported=True, keptAt=int(time.time() * 1000))
            db.execute("UPDATE sources SET metadata=? WHERE fid=?", (dumps(s), fid))
            idx.files[label] = s
            dirty[sid] = None
        idx.refresh(dirty)
        db.execute("DELETE FROM state WHERE k='quotas'")
    return dict(
        added=idx.stats()["records"] - before, sources=len(dirty), safety=safety
    )
