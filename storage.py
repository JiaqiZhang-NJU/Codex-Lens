"""SQLite call index. The writer only keeps per-source cursors and titles in memory."""

from collections import defaultdict
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import json
import sqlite3
import time
import zstandard

import logs
import metrics
import adaptive
import journal

SCHEMA = 4
FIELDS = "t,model,effort,tier,i,c,w,o,q,turn,derived,provider,account,billing,path"
METRICS = ("bad", "resets", "repeats", "fallback", "missing")
DDL = """
CREATE TABLE IF NOT EXISTS sources(fid INTEGER PRIMARY KEY,path TEXT UNIQUE NOT NULL,metadata TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS calls(
 fid INTEGER NOT NULL,sid TEXT NOT NULL,t INTEGER,model TEXT,effort TEXT,tier TEXT,i INTEGER,c INTEGER,w INTEGER,o INTEGER,q INTEGER,turn TEXT,derived INTEGER,
 provider TEXT,account TEXT,billing TEXT,path TEXT,sig TEXT,project TEXT,slot INTEGER,d INTEGER,m INTEGER,
 factor INTEGER,output_factor REAL,priority INTEGER,hidden INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS samples(fid INTEGER,sid TEXT,t INTEGER,plan TEXT,windows TEXT,sig TEXT,account TEXT,hidden INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS threads(sid TEXT PRIMARY KEY,parent TEXT,fork TEXT,kind TEXT,path TEXT,provider TEXT,
 archive INTEGER,root TEXT,merged INTEGER,conflicts INTEGER,inherited INTEGER,n INTEGER);
CREATE TABLE IF NOT EXISTS hourly(sid TEXT,slot INTEGER,d INTEGER,m INTEGER,project TEXT,model TEXT,effort TEXT,tier TEXT,
 provider TEXT,account TEXT,billing TEXT,priority INTEGER,start INTEGER,end INTEGER,n INTEGER,
 i INTEGER,c INTEGER,w INTEGER,o INTEGER,q INTEGER,uncached INTEGER,read_units INTEGER,write_units INTEGER,output_units REAL);
CREATE TABLE IF NOT EXISTS state(k TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS hourly_time ON hourly(slot);
CREATE INDEX IF NOT EXISTS hourly_thread ON hourly(sid,slot);
CREATE INDEX IF NOT EXISTS hourly_model ON hourly(model,slot);
CREATE INDEX IF NOT EXISTS hourly_project ON hourly(project,slot);
CREATE INDEX IF NOT EXISTS hourly_account ON hourly(account,slot);
CREATE INDEX IF NOT EXISTS calls_source ON calls(fid);
CREATE INDEX IF NOT EXISTS calls_thread ON calls(sid,slot);
CREATE INDEX IF NOT EXISTS calls_time ON calls(t);
CREATE INDEX IF NOT EXISTS calls_model ON calls(model,t);
CREATE INDEX IF NOT EXISTS calls_project ON calls(project,t);
CREATE INDEX IF NOT EXISTS calls_account ON calls(account,t);
CREATE INDEX IF NOT EXISTS samples_thread ON samples(sid);
CREATE INDEX IF NOT EXISTS samples_source ON samples(fid);
CREATE INDEX IF NOT EXISTS samples_time ON samples(t);
"""
UNITS = """ SELECT sid,slot,d,m,project,model,effort,tier,coalesce(nullif(provider,''),'未知'),
 coalesce(nullif(account,''),'anonymous'),billing,priority,min(t),max(t),count(*),
 sum(i),sum(c),sum(w),sum(o),sum(q),sum((i-c-w)*factor),sum(c*factor),sum(w*factor),sum(o*output_factor)"""
VISIBLE = " FROM calls WHERE hidden=0 AND sid=?"
ROLLUP = "INSERT INTO hourly " + UNITS + VISIBLE
# Regenerable on upgrade. Keep the portable backup schema unchanged.
TASK_DDL = """
CREATE TABLE IF NOT EXISTS task_hours AS SELECT hourly.*,cast('' AS TEXT) turn FROM hourly WHERE 0;
CREATE INDEX IF NOT EXISTS task_time ON task_hours(slot);
CREATE INDEX IF NOT EXISTS task_source ON task_hours(sid,slot);
"""
TASK_ROLLUP = "INSERT INTO task_hours " + UNITS + ",turn" + VISIBLE
GROUP = " GROUP BY slot,project,model,effort,tier,provider,account,billing,priority"


def stamp(d):
    return round(d.timestamp() * 1000)


@lru_cache(4096)
def times(minute):
    t = minute * 60000
    local = datetime.fromtimestamp(t / 1000)
    slot = t - local.minute * 60000
    d = local.replace(hour=0, minute=0, second=0, microsecond=0)
    return slot, stamp(d), stamp(d.replace(day=1))


def project_key(path):
    return path.lower() if len(path) >= 3 and path[1:3] == ":/" else path


def values(fid, s, call):
    t, model, effort, tier, i = call[:5]
    path = call[14] or s["project"] or "未记录项目"
    long = model.startswith("gpt-") and i > 272000
    priority = model.startswith("gpt-") and tier in ("priority", "fast")
    # UTC day zero was a Thursday. Peak times are expressed in UTC.
    h = t // 3600000 % 24
    peak = (
        model.startswith("deepseek-")
        and (t // 86400000 + 3) % 7 < 5
        and (1 <= h < 4 or 6 <= h < 10)
    )
    return (
        fid,
        s["sid"],
        *call,
        project_key(path),
        *times(t // 60000),
        2 if peak or long else 1,
        2 if peak else 1.5 if long else 1,
        int(priority),
    )


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def open_db(folder, readonly=False):
    db = sqlite3.connect(folder / "usage.db", timeout=15)
    db.execute("PRAGMA busy_timeout=15000")
    db.execute("PRAGMA cache_size=-12288")
    db.execute("PRAGMA trusted_schema=OFF")
    if readonly:
        db.execute("PRAGMA query_only=ON")
    else:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=NORMAL")
    return db


class Index:
    def __init__(self, roots, folder):
        self.folder = folder
        self.roots = roots
        self.errors = {}
        self.failures = {}
        self.offline = set()
        self.retention = 0
        self.retained = 0
        self.count = 0
        self.titles = {}
        self.title_stat = None
        self.db = db = open_db(folder)
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA:
            db.close()
            raise ValueError("Unsupported newer cache")
        db.executescript(DDL + TASK_DDL)
        self.migrate = version != SCHEMA
        self.files = {
            Path(path): json.loads(data)
            for path, data in db.execute("SELECT path,metadata FROM sources")
        }
        self.zone = dumps([time.tzname, time.timezone, time.daylight])
        self.reset = self.migrate or self.setting("zone") != self.zone
        self.count = len(self.files)
        if not self.reset and self.setting("taskCatalog") != self.catalog():
            # Older binaries can update the source ledger without maintaining this rollup.
            with db:
                db.execute("DELETE FROM task_hours")
                for (sid,) in db.execute("SELECT sid FROM threads"):
                    db.execute(TASK_ROLLUP + GROUP + ",turn", (sid,))
                self.put("taskCatalog", self.catalog())

    def catalog(self):
        return logs.digest(
            dumps(
                sorted(
                    (
                        s["fid"],
                        s["sid"],
                        s["mtime"],
                        s["size"],
                        s.get("marker", ""),
                        s["n"],
                    )
                    for s in self.files.values()
                )
            ).encode()
        )

    def setting(self, name):
        row = self.db.execute("SELECT value FROM state WHERE k=?", (name,)).fetchone()
        return row[0] if row else None

    def put(self, k, value):
        self.db.execute("INSERT OR REPLACE INTO state VALUES(?,?)", (k, value))

    def close(self):
        self.db.close()
        times.cache_clear()

    def clear(self):
        self.reset = True

    def read_titles(self):
        sig = []
        for home in self.roots:
            try:
                st = (home / "session_index.jsonl").stat()
                sig.append((st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append(0)
        if sig == self.title_stat:
            return False
        self.title_stat = sig
        before = self.titles
        self.titles = logs.load_titles(self.roots)
        return before != self.titles

    def remove(self, fid):
        for table in ("calls", "samples", "sources"):
            self.db.execute("DELETE FROM " + table + " WHERE fid=?", (fid,))

    def ingest(self, path, st, prior, dirty, *, force=False):
        s = logs.parse_file(path, None if self.reset or force else prior, st)
        sid = s["sid"]
        continuing = prior and s.pop("continued", False) and prior["sid"] == sid
        if not continuing:
            if prior:
                # Rotation may reuse the same filename for a different or shorter session.
                if self.retention and (
                    sid != prior["sid"] or len(s["calls"]) < prior["n"]
                ):
                    saved = self.folder / "history" / f"{prior['fid']}-{time.time_ns()}"
                    meta = dict(prior, keptAt=int(time.time() * 1000))
                    self.db.execute(
                        "UPDATE sources SET path=?,metadata=? WHERE fid=?",
                        (str(saved), dumps(meta), meta["fid"]),
                    )
                    self.files[saved] = meta
                    self.count += 1
                    self.retained += 1
                else:
                    self.remove(prior["fid"])
                dirty[prior["sid"]] = None
            s["fid"] = self.db.execute(
                "INSERT INTO sources(path,metadata) VALUES(?,?)", (str(path), "")
            ).lastrowid
            s["n"] = 0
        fid = s["fid"]
        calls, rates = s.pop("calls"), s.pop("rates")
        s["n"] += len(calls)
        self.db.executemany(
            """INSERT INTO calls(fid,sid,t,model,effort,tier,i,c,w,o,q,turn,derived,provider,account,billing,path,sig,project,slot,d,m,factor,output_factor,priority)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (values(fid, s, c) for c in calls),
        )
        self.db.executemany(
            "INSERT INTO samples(fid,sid,t,plan,windows,sig,account) VALUES(?,?,?,?,?,?,?)",
            (
                (fid, sid, t, plan, dumps(ws), sig, acc)
                for t, plan, ws, sig, acc in rates
            ),
        )
        self.db.execute("UPDATE sources SET metadata=? WHERE fid=?", (dumps(s), fid))
        self.files[path] = s
        if not continuing or any(
            s[k] != prior[k]
            for k in ("parent", "fork", "source", "project", "provider", "seen_meta")
        ):
            dirty[sid] = None
        elif calls or rates or any(s[k] != prior[k] for k in (*METRICS, "skips")):
            slots = dirty.setdefault(sid, set())
            if slots is not None:
                slots.update(times(c[0] // 60000)[0] for c in calls)

    def scan(self, progress=lambda *a: None, stop=lambda: False):
        found = logs.discover(self.roots)
        # A temporarily unmounted root is not evidence of a deleted file.
        unavailable = {
            root / sub
            for root in self.roots
            for sub in ("sessions", "archived_sessions")
            if not (root / sub).is_dir()
        }
        offline = {
            p for p in unavailable if any(f.is_relative_to(p) for f in self.files)
        }
        if self.reset and offline and self.files:
            raise OSError("Source unavailable, cancelling rebuild")
        changed_sources = offline != self.offline
        self.offline = offline
        self.count = len(found)
        changed = self.read_titles() or changed_sources
        dirty = {}
        db = self.db
        with db:
            if self.reset:
                # Rebuild derived statistics, keeping records with no active file.
                if self.migrate:
                    for table in ("sources", "calls", "samples"):
                        db.execute("DELETE FROM " + table)
                    self.files = {}
                else:
                    # Reparse before replacing any source. A failed read keeps its old rows.
                    for s in self.files.values():
                        dirty[s["sid"]] = None
                    for table in ("calls", "samples"):
                        db.execute("UPDATE " + table + " SET hidden=0 WHERE hidden<>0")
                for table in ("threads", "hourly", "task_hours"):
                    db.execute("DELETE FROM " + table)
                if self.migrate or self.retention == 0:
                    db.execute("DELETE FROM state WHERE k='restored'")
                times.cache_clear()
                changed = True
            missing = self.files.keys() - found.keys()
            retained = set()
            saved = self.setting("restored")
            if saved is not None:
                retained = (
                    missing
                    if saved == "1"
                    else missing.intersection(Path(p) for p in json.loads(saved))
                )
                if retained:
                    value = dumps(sorted(map(str, retained)))
                    if value != saved:
                        self.put("restored", value)
                else:
                    db.execute("DELETE FROM state WHERE k='restored'")
            now = int(time.time() * 1000)
            for path, s in self.files.items():
                if path in found:
                    if s.pop("keptAt", None) is not None:
                        db.execute(
                            "UPDATE sources SET metadata=? WHERE fid=?",
                            (dumps(s), s["fid"]),
                        )
                        dirty[s["sid"]] = None
                    continue
                if any(path.is_relative_to(p) for p in offline):
                    retained.add(path)
                    continue
                if s.get("imported") or self.retention or path in retained:
                    if not s.get("keptAt"):
                        s["keptAt"] = now
                        db.execute(
                            "UPDATE sources SET metadata=? WHERE fid=?",
                            (dumps(s), s["fid"]),
                        )
                        dirty[s["sid"]] = None
                    if (
                        s.get("imported")
                        or self.retention <= 0
                        or now - s["keptAt"] < self.retention * 86400000
                    ):
                        retained.add(path)
            self.retained = sum(bool(self.files[p].get("keptAt")) for p in retained)
            self.count += len(retained)
            for path in missing - retained:
                old = self.files.pop(path)
                self.remove(old["fid"])
                dirty[old["sid"]] = None
            todo = []
            for path, st in found.items():
                old = self.files.get(path)
                if (
                    self.reset
                    or path in self.failures
                    or not old
                    or old["size"] != st.st_size
                    or old["mtime"] != st.st_mtime_ns
                ):
                    todo.append((path, st))
            errors = {}
            failures = {}
            for n, (path, st) in enumerate(
                sorted(todo, key=lambda x: -x[1].st_mtime_ns)
            ):
                if stop():
                    db.rollback()
                    self.reset = True
                    return False
                progress(n, len(todo), self.count)
                try:
                    self.ingest(path, st, self.files.get(path), dirty)
                except (OSError, zstandard.ZstdError) as e:
                    failures[path] = type(e).__name__
                    errors[
                        path.name
                        if path.name not in errors
                        else f"{path.name} ({n + 1})"
                    ] = type(e).__name__
            if self.reset and self.setting("zone") != self.zone and dirty:
                for path, s in self.files.items():
                    if s.get("keptAt") or path in failures:
                        rows = list(
                            db.execute(
                                "SELECT rowid,t FROM calls WHERE fid=?", (s["fid"],)
                            )
                        )
                        db.executemany(
                            "UPDATE calls SET slot=?,d=?,m=? WHERE rowid=?",
                            ((*times(t // 60000), rid) for rid, t in rows),
                        )
            if dirty or self.reset:
                self.refresh(dirty)
                db.execute("DELETE FROM state WHERE k='quotas'")
            if self.reset:
                # Older versions used a regenerable file cache. Drop only after successful import.
                db.execute("DROP TABLE IF EXISTS files")
                db.execute(f"PRAGMA user_version={SCHEMA}")
                self.put("zone", self.zone)
                self.reset = self.migrate = False
            changed = changed or bool(dirty) or self.errors != errors
            self.errors = errors
            self.failures = failures
        return changed

    def layout(self):
        grouped = defaultdict(list)
        for path, source in self.files.items():
            grouped[source["sid"]].append((path, source))
        for copies in grouped.values():
            copies.sort(
                key=lambda x: (
                    not x[1].get("keptAt"),
                    x[1]["n"],
                    x[1]["mtime"],
                    str(x[0]),
                ),
                reverse=True,
            )
        return grouped

    def duplicates(self, copies):
        merged = conflicts = 0
        seen = set()
        known = set()
        samples = set()
        for i, (_, s) in enumerate(copies):
            fid = s["fid"]
            slots = {(t, turn): m for t, turn, u, m in seen}
            skip = []
            fresh = []
            for rowid, t, turn, a, c, w, o, q, m in self.db.execute(
                "SELECT rowid,t,turn,i,c,w,o,q,model FROM calls WHERE fid=? ORDER BY rowid",
                (fid,),
            ):
                token = t, turn, (a, c, w, o, q), m
                if i and token[:3] in known:
                    skip.append((rowid,))
                elif i and turn and slots.get((t, turn)) == m:
                    skip.append((rowid,))
                    conflicts += 1
                else:
                    fresh.append(token)
                    if i:
                        merged += 1
            seen.update(fresh)
            known = {v[:3] for v in seen}
            self.db.executemany("UPDATE calls SET hidden=1 WHERE rowid=?", skip)
            skip = []
            for rowid, *r in self.db.execute(
                "SELECT rowid,t,plan,windows,sig,account FROM samples WHERE fid=? ORDER BY rowid",
                (fid,),
            ):
                if tuple(r) in samples:
                    skip.append((rowid,))
                else:
                    samples.add(tuple(r))
            self.db.executemany("UPDATE samples SET hidden=1 WHERE rowid=?", skip)
        return merged, conflicts

    def refresh(self, dirty):
        db = self.db
        grouped = self.layout()
        dependents = defaultdict(set)
        for child, rows in grouped.items():
            s = rows[0][1]
            for parent in (s["parent"], s["fork"]):
                if parent:
                    dependents[parent].add(child)
        todo = list(dirty)
        for sid in todo:
            for child in dependents[sid]:
                if child not in dirty:
                    todo.append(child)
                dirty[child] = None
        # Resolve every copy before using its signatures to suppress inherited rows.
        resolved = {}
        for sid in todo:
            copies = grouped.get(sid)
            if not copies:
                continue
            if not self.reset and (
                dirty[sid] is None
                or len(copies) > 1
                or copies[0][1]["parent"]
                or copies[0][1]["fork"]
            ):
                for table in ("calls", "samples"):
                    db.execute(
                        "UPDATE " + table + " SET hidden=0 WHERE sid=? AND hidden<>0",
                        (sid,),
                    )
            if len(copies) > 1:
                resolved[sid] = self.duplicates(copies)
        for sid in todo:
            copies = grouped.get(sid)
            if not copies:
                db.execute("DELETE FROM hourly WHERE sid=?", (sid,))
                db.execute("DELETE FROM task_hours WHERE sid=?", (sid,))
                db.execute("DELETE FROM threads WHERE sid=?", (sid,))
                continue
            path, s = copies[0]
            parent, fork = s["parent"], s["fork"]
            ancestors = set()
            stack = [parent, fork]
            while stack:
                x = stack.pop()
                if x and x in grouped and x != sid and x not in ancestors:
                    ancestors.add(x)
                    a = grouped[x][0][1]
                    stack.extend([a["parent"], a["fork"]])
            root = sid
            for _ in range(32):
                x = grouped[root][0][1]["parent"]
                if x not in grouped or not x or x == sid:
                    break
                root = x
            slots = dirty[sid]
            fast = (
                slots is not None
                and len(copies) == 1
                and not ancestors
                and len(slots) < 300
            )
            merged, conflicts = resolved.get(sid, (0, 0))
            inherited = 0
            if not fast:
                if ancestors:
                    for ancestor in ancestors:
                        for table in ("calls", "samples"):
                            inherited_count = db.execute(
                                "UPDATE "
                                + table
                                + " SET hidden=2 WHERE sid=? AND hidden=0 AND sig IN (SELECT sig FROM calls WHERE sid=? AND hidden<>1)",
                                (sid, ancestor),
                            ).rowcount
                            if table == "calls":
                                inherited += inherited_count
            if not fast and (root != sid or not s["project"] or not self.reset):
                db.execute(
                    "UPDATE calls SET project=? WHERE sid=? AND path=''",
                    (
                        project_key(
                            s["project"]
                            or grouped[root][0][1]["project"]
                            or "未记录项目"
                        ),
                        sid,
                    ),
                )
            args = [sid]
            where = ""
            if fast:
                where = (
                    " AND slot IN (" + ",".join("?" * len(slots)) + ")"
                    if slots
                    else " AND 0"
                )
                args += list(slots)
            db.execute("DELETE FROM hourly WHERE sid=?" + where, args)
            db.execute(ROLLUP + where + GROUP, args)
            db.execute("DELETE FROM task_hours WHERE sid=?" + where, args)
            db.execute(TASK_ROLLUP + where + GROUP + ",turn", args)
            db.execute(
                "INSERT OR REPLACE INTO threads VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    sid,
                    parent,
                    fork,
                    s["source"],
                    s["project"],
                    s["provider"],
                    int("archived_sessions" in path.parts),
                    root,
                    merged,
                    conflicts,
                    inherited,
                    s["n"] + merged - inherited,
                ),
            )

        self.put("taskCatalog", self.catalog())

    def stats(self):
        layout = self.layout()
        stats = dict(
            files=self.count,
            loaded=len(self.files),
            errors=self.errors,
            offline=len(self.offline),
            retained=self.retained,
            compressed=sum(p.suffix == ".zst" for p in self.files),
            archived=sum("archived_sessions" in p.parts for p in self.files),
            duplicates=len(self.files) - len(layout),
            orphans=0,
            **{k: 0 for k in METRICS},
        )
        row = self.db.execute(
            "SELECT sum(merged),sum(conflicts),sum(inherited),sum(n),sum(n>0) FROM threads"
        ).fetchone()
        stats.update(
            zip(
                ("merged", "conflicts", "inherited", "records", "sessions"),
                [x or 0 for x in row],
            )
        )
        for copies in layout.values():
            s = copies[0][1]
            for k in METRICS:
                stats[k] += s[k]
            stats["inherited"] += s["skips"]
            if any(k and k not in layout for k in (s["parent"], s["fork"])):
                stats["orphans"] += 1
        stats["first"] = self.db.execute(
            "SELECT t FROM calls WHERE hidden=0 ORDER BY t LIMIT 1"
        ).fetchone()
        stats["first"] = stats["first"][0] if stats["first"] else 0
        return stats

    def rate_rows(self):
        for t, p, w, a in self.db.execute(
            "SELECT t,plan,windows,account FROM samples WHERE hidden=0 ORDER BY t,rowid"
        ):
            yield t, p, json.loads(w), a

    def observed(self, first, now, account):
        return (
            self.db.execute(
                """SELECT sum(i+o) FROM calls c JOIN threads s USING(sid) WHERE t>? AND t<=? AND hidden=0 AND model GLOB 'gpt-*'
         AND c.provider IN ('openai','') AND account=? AND billing<>'api' AND kind<>'review'""",
                (first, now, account),
            ).fetchone()[0]
            or 0
        )

    def quotas(self):
        cache = self.setting("quotas")
        if cache is not None:
            cached = json.loads(cache)
            if all(q.get("generation") == 18 for q in cached) and all(
                "time" in w and ("validation" in w or w.get("invalid"))
                for q in cached
                for w in q["windows"]
            ):
                return cached
        # Limit the working set to one account and the history relevant to its forecast.
        reports = []
        journal_key = "issuedForecasts"
        try:
            entries = json.loads(self.setting(journal_key) or "[]")
            if not isinstance(entries, list) or any(
                not isinstance(x, dict) or x.get("v") != 1 for x in entries
            ):
                raise ValueError()
        except (ValueError, TypeError):
            entries = []
        for account, latest in self.db.execute(
            "SELECT account,max(t) FROM samples WHERE hidden=0 GROUP BY account"
        ):
            cutoff = latest - 180 * 86400000
            samples = [
                (t, p, json.loads(w), account)
                for t, p, w in self.db.execute(
                    """SELECT t,plan,windows FROM samples
             WHERE hidden=0 AND account=? AND t>=? ORDER BY t DESC,rowid DESC LIMIT 50001""",
                    (account, cutoff),
                )
            ]
            limited = len(samples) > 50000
            if limited:
                samples.pop()
            samples.reverse()
            signals = adaptive.from_db(self.db, account, cutoff)
            q = metrics.forecast(samples, self.observed, signals)
            if q:
                q["generation"] = 18
                now = int(time.time() * 1000)
                try:
                    journal.update(entries, q, samples, now)
                except (ValueError, KeyError, TypeError, IndexError, OverflowError):
                    # Discard invalid derived state from a foreign cache, never the call ledger.
                    entries = []
                    journal.update(entries, q, samples, now)
                q["limited"] = limited
                reports.append(q)
        reports.sort(key=lambda q: -q["time"])
        with self.db:
            self.put("quotas", dumps(reports))
            self.put(journal_key, dumps(entries))
        return reports

    def snapshot(self):
        """Compatibility export for tests and offline tools. Never used in the dashboard."""
        items = []
        for row in self.db.execute(
            "SELECT sid,parent,fork,kind,path,provider,archive FROM threads WHERE n>0"
        ):
            s = dict(
                zip(
                    ("id", "parent", "fork", "kind", "path", "provider", "archive"), row
                )
            )
            s["title"] = self.titles.get(s["id"], "")
            s["calls"] = [
                list(r)
                for r in self.db.execute(
                    f"SELECT {FIELDS} FROM calls WHERE hidden=0 AND sid=? ORDER BY t,rowid",
                    (s["id"],),
                )
            ]
            items.append(s)
        return items, list(self.rate_rows()), self.stats()
