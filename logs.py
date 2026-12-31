"""Read only Codex usage metadata. Each cache entry belongs to a single log."""

from __future__ import annotations
from datetime import datetime
from pathlib import Path
import hashlib
import io
import json
import os
import re
import sqlite3
import zlib

import zstandard

VERSION = 3
KEYS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
)
TYPES = re.compile(rb'"type"\s*:\s*"(session_meta|turn_context|event_msg)"')
EVENTS = re.compile(
    rb'"type"\s*:\s*"(token_count|thread_settings_applied|task_started)"'
)
MAX_LINE = 16 * 1024**2


def digest(data):
    return hashlib.blake2b(data, digest_size=16).hexdigest()


def stamp(iso):
    return round(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def clean(s, limit=200):
    return str(s or "").encode("utf-8", "replace").decode().strip()[:limit]


def project_path(s):
    return clean(s, 1200).replace("\\", "/").removeprefix("//?/").rstrip("/")


def capture_usage(d):
    if not d or "input_tokens" not in d or "output_tokens" not in d:
        return None
    return [int(d.get(k) or 0) for k in KEYS]


def initial(name):
    return dict(
        sid=name.removesuffix(".zst").removesuffix(".jsonl"),
        parent="",
        fork="",
        project="",
        source="main",
        provider="",
        account="",
        auth="",
        missing=0,
        model="",
        effort="",
        tier="",
        turn="",
        offset=0,
        marker="",
        seen_meta=False,
        started=False,
        last=None,
        calls=[],
        rates=[],
        bad=0,
        repeats=0,
        skips=0,
        resets=0,
        fallback=0,
        lines=0,
    )


def identity(s, p):
    """Capture only non-secret metadata. A provider alone is not proof of billing."""
    provider = clean(p.get("model_provider_id") or p.get("model_provider"))
    if provider and provider != s["provider"]:
        s.update(provider=provider, auth="", account="")
    for field in ("creator_account_id", "account_id"):
        if field in p:
            s["account"] = digest(clean(p[field]).encode())[:12] if p[field] else ""
            break
    if "auth_mode" in p or "auth_type" in p:
        s["auth"] = (
            clean(p.get("auth_mode") or p.get("auth_type")).lower().replace("_", "")
        )


def billing(s, limits):
    if s["auth"] in ("apikey", "api-key", "api"):
        return "api"
    if s["provider"] == "openai" and (
        s["auth"] in ("chatgpt", "chatgptauthtokens")
        or (
            limits.get("plan_type")
            and limits.get("limit_id", "codex") in (None, "codex")
        )
    ):
        return "plan"
    return "unknown"


def apply_record(s, r):
    p = r.get("payload") or {}
    typ = r["type"]
    if typ == "session_meta":
        # A fork may contain a second session_meta copied from the parent.
        if s["seen_meta"]:
            return
        s["seen_meta"] = True
        s["sid"] = clean(p.get("id") or p.get("session_id") or s["sid"])
        s["project"] = project_path(p.get("cwd"))
        identity(s, p)
        s["fork"] = clean(p.get("forked_from_id"))
        src = p.get("source")
        sub = src.get("subagent") if isinstance(src, dict) else None
        spawn = sub.get("thread_spawn") or {} if isinstance(sub, dict) else {}
        s["parent"] = clean(p.get("parent_thread_id") or spawn.get("parent_thread_id"))
        if isinstance(sub, dict) and sub.get("other") == "guardian":
            s["source"] = "review"
        elif sub is not None or s["parent"]:
            s["source"] = "agent"
        return
    if typ == "turn_context":
        identity(s, p)
        s["model"] = clean(p.get("model") or s["model"])
        s["effort"] = clean(p.get("effort") or p.get("reasoning_effort"))
        s["turn"] = clean(p.get("turn_id"))
        if p.get("cwd"):
            s["project"] = project_path(p.get("cwd"))
        return
    if typ != "event_msg":
        return
    event = p.get("type")
    if event == "thread_settings_applied":
        a = p.get("thread_settings") or {}
        s["tier"] = clean(a.get("service_tier"))
        s["effort"] = clean(a.get("reasoning_effort") or s["effort"])
        s["model"] = clean(a.get("model") or s["model"])
        identity(s, a)
        return
    if event == "task_started":
        s["started"] = True
        s["turn"] = clean(p.get("turn_id"))
        return
    if event != "token_count":
        return
    ts = stamp(r["timestamp"])
    identity(s, p)
    limits = p.get("rate_limits") or {}
    mode = billing(s, limits)
    rate = None
    if (limits.get("limit_id") or "codex") == "codex":
        ws = []
        for slot in ("primary", "secondary"):
            w = limits.get(slot) or {}
            if (
                w.get("window_minutes")
                and w.get("resets_at")
                and w.get("used_percent") is not None
            ):
                used = float(w["used_percent"])
                if 0 <= used <= 100:
                    ws.append(
                        [int(w["window_minutes"]), int(w["resets_at"]) * 1000, used]
                    )
        if ws and s["provider"] in ("openai", "") and mode != "api":
            rate = [ts, clean(limits.get("plan_type")), ws, None, s["account"]]
            s["rates"].append(rate)
    info = p.get("info") or {}
    cum = capture_usage(info.get("total_token_usage"))
    last = capture_usage(info.get("last_token_usage"))
    if not cum and not last:
        s["missing"] += 1
        return
    prev = s["last"]
    if rate and cum and last:
        rate[3] = digest(str((cum, last)).encode())
    if cum:
        s["last"] = cum
        if prev == cum:
            s["repeats"] += 1
            return
        if prev and (cum[0] < prev[0] or cum[3] < prev[3]):
            s["resets"] += 1
    # Initial accumulated counters on forks may include the entire parent thread.
    if s["parent"] and not s["started"] and not s["turn"] and cum and cum != last:
        s["skips"] += 1
        return
    method = 0
    if not last:
        if not prev and (s["fork"] or s["parent"]):
            s["skips"] += 1
            return
        delta = [a - b for a, b in zip(cum, prev or [0] * 5)]
        last = delta if min(delta) >= 0 else cum
        s["fallback"] += 1
        method = 1
    i, c, w, o, q = last
    if min(last) < 0 or c + w > i or q > o:
        s["bad"] += 1
        return
    if not i + o:
        return
    # Cumulative + last counters identify replayed prefixes even if timestamps were replaced.
    sig = (
        digest(str((cum, last)).encode())
        if cum
        else digest(str((ts, last, s["turn"])).encode())
    )
    s["calls"].append(
        [
            ts,
            s["model"] or "未知模型",
            s["effort"] or "未记录",
            s["tier"] or "default",
            i,
            c,
            w,
            o,
            q,
            s["turn"],
            method,
            s["provider"],
            s["account"],
            mode,
            s["project"],
            sig,
        ]
    )


def tail_marker(fp, pos):
    fp.seek(max(0, pos - 256))
    return digest(fp.read(min(256, pos)))


def parse_file(path, prev, stat):
    """Continue only after a complete line with a verified prefix and tail."""
    packed = path.suffix == ".zst"
    with path.open("rb") as fp:
        if (
            not packed
            and prev
            and stat.st_size > prev["size"]
            and prev["offset"]
            and prev["marker"] == tail_marker(fp, prev["offset"])
            and prev["head"] == tail_marker(fp, min(256, prev["offset"]))
        ):
            s = {**prev, "calls": prev["calls"].copy(), "rates": prev["rates"].copy()}
        else:
            s = initial(path.name)
        fp.seek(s["offset"])
        stream = (
            io.BufferedReader(
                zstandard.ZstdDecompressor().stream_reader(fp, closefd=False),
                buffer_size=256 * 1024,
            )
            if packed
            else fp
        )
        while True:
            line = stream.readline(MAX_LINE)
            if not line:
                break
            length = len(line)
            if not line.endswith(b"\n") and length == MAX_LINE:
                prefix_before_long = line[:256]
                while line and not line.endswith(b"\n"):
                    line = stream.readline(MAX_LINE)
                    length += len(line)
                if not line and not packed:
                    break
                s["offset"] += length
                s["lines"] += 1
                if b'"token_count"' in prefix_before_long:
                    s["bad"] += 1
                continue
            partial = not line.endswith(b"\n") and not packed
            # Codex appends newline-terminated JSON. A writer can be halfway through a line.
            if partial:
                try:
                    json.loads(line)
                except (ValueError, UnicodeError):
                    break
            s["lines"] += 1
            s["offset"] += length
            prefix = line[:256]
            typ = TYPES.search(prefix)
            if not typ or (typ[1] == b"event_msg" and not EVENTS.search(prefix)):
                continue
            try:
                apply_record(s, json.loads(line))
            except (
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                OverflowError,
                OSError,
            ):
                s["bad"] += 1
        if packed:
            stream.close()
        else:
            s["marker"] = tail_marker(fp, s["offset"])
            s["head"] = tail_marker(fp, min(256, s["offset"]))
    s.update(size=stat.st_size, mtime=stat.st_mtime_ns)
    return s


def discover(roots):
    found = {}

    def visit(base):
        # Directory listings supply size and write time for compressed, immutable archives.
        # Active JSONL files need fresh stat calls even if their writer is still open.
        try:
            with os.scandir(base) as entries:
                for item in entries:
                    try:
                        if item.is_dir(follow_symlinks=False):
                            if not os.path.isjunction(item.path):
                                visit(item.path)
                        elif item.name.endswith(
                            (".jsonl", ".jsonl.zst")
                        ) and item.is_file(follow_symlinks=False):
                            path = Path(item.path)
                            found[path] = (
                                item.stat()
                                if item.name.endswith(".zst")
                                else path.stat()
                            )
                    except FileNotFoundError:
                        continue
        except FileNotFoundError:
            pass

    for home in roots:
        for folder in ("sessions", "archived_sessions"):
            visit(home / folder)
    return found


def load_titles(roots):
    titles = {}
    for root in roots:
        try:
            with (root / "session_index.jsonl").open("rb") as f:
                for line in f:
                    try:
                        p = json.loads(line)
                        if p.get("thread_name"):
                            titles[clean(p["id"])] = clean(p["thread_name"], 160)
                    except (ValueError, KeyError, TypeError, AttributeError):
                        pass
        except OSError:
            pass
    return titles


class Index:
    """Single writer. Cached payloads contain counters and metadata only."""

    def __init__(self, roots, folder):
        self.roots = roots
        self.files = {}
        self.errors = {}
        self.count = 0
        self.titles = {}
        self.title_stat = None
        self.db = sqlite3.connect(folder / "usage.db")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS files (id TEXT PRIMARY KEY,v INTEGER, payload BLOB)"
        )
        for name, v, data in self.db.execute("SELECT id,v,payload FROM files"):
            if v != VERSION:
                continue
            try:
                self.files[Path(name)] = json.loads(zlib.decompress(data))
            except (ValueError, zlib.error):
                pass

    def close(self):
        self.db.close()

    def scan(self, progress=lambda *a: None, stop=lambda: False):
        found = discover(self.roots)
        self.count = len(found)
        changed = False
        sig = []
        for root in self.roots:
            try:
                st = (root / "session_index.jsonl").stat()
                sig.append((st.st_mtime_ns, st.st_size))
            except OSError:
                sig.append(0)
        if sig != self.title_stat:
            self.title_stat = sig
            titles = load_titles(self.roots)
            changed = self.titles != titles
            self.titles = titles
        for path in self.files.keys() - found.keys():
            del self.files[path]
            self.db.execute("DELETE FROM files WHERE id=?", (str(path),))
            changed = True
        todo = []
        for path, st in found.items():
            old = self.files.get(path)
            if not old or st.st_size != old["size"] or st.st_mtime_ns != old["mtime"]:
                todo.append((path, st))
        todo.sort(key=lambda item: -item[1].st_mtime_ns)
        errors = {}
        for n, (path, st) in enumerate(todo):
            if stop():
                break
            progress(n, len(todo), self.count)
            try:
                prior = self.files.get(path)
                s = parse_file(path, prior, st)
                raw = json.dumps(s, separators=(",", ":"), ensure_ascii=False).encode()
                self.db.execute(
                    "INSERT OR REPLACE INTO files VALUES (?,?,?)",
                    (str(path), VERSION, zlib.compress(raw, 1)),
                )
                self.files[path] = s
                if not prior or any(
                    s[k] != prior[k]
                    for k in (
                        "calls",
                        "rates",
                        "bad",
                        "missing",
                        "repeats",
                        "skips",
                        "resets",
                        "fallback",
                        "sid",
                    )
                ):
                    changed = True
            except (OSError, zstandard.ZstdError) as e:
                errors[path.name] = type(e).__name__
            if n % 40 == 39:
                self.db.commit()
        self.db.commit()
        changed = changed or errors != self.errors
        self.errors = errors
        return changed

    def snapshot(self):
        paths = sorted(
            self.files,
            key=lambda p: (len(self.files[p]["calls"]), self.files[p]["mtime"]),
        )
        # A second device may have only the suffix of an existing session.
        chosen, merged, conflicts = merge_copies(self.files, paths)
        all_sigs = {sid: {c[-1] for c in s["calls"]} for sid, (_, s) in chosen.items()}
        stats = dict(
            files=self.count,
            loaded=len(paths),
            compressed=sum(p.suffix == ".zst" for p in paths),
            archived=sum("archived_sessions" in p.parts for p in paths),
            errors=self.errors,
            duplicates=len(paths) - len(chosen),
            merged=merged,
            conflicts=conflicts,
            missing=0,
            orphans=0,
            inherited=0,
            repeats=0,
            bad=0,
            resets=0,
            fallback=0,
        )
        sessions = []
        samples = []
        for sid, (path, s) in chosen.items():
            for k in ["bad", "resets", "repeats", "fallback", "missing"]:
                stats[k] += s[k]
            stats["inherited"] += s["skips"]
            ancestors = set()
            stack = [s["parent"], s["fork"]]
            if any(a and a not in chosen for a in stack):
                stats["orphans"] += 1
            while stack:
                parent = stack.pop()
                if (
                    parent
                    and parent in chosen
                    and parent != sid
                    and parent not in ancestors
                ):
                    ancestors.add(parent)
                    a = chosen[parent][1]
                    stack.extend([a["parent"], a["fork"]])
            calls = []
            for c in s["calls"]:
                if any(c[-1] in all_sigs[a] for a in ancestors):
                    stats["inherited"] += 1
                else:
                    calls.append(c[:-1])
            if calls:
                sessions.append(
                    dict(
                        id=sid,
                        parent=s["parent"],
                        fork=s["fork"],
                        kind=s["source"],
                        path=s["project"],
                        title=self.titles.get(sid, ""),
                        provider=s["provider"],
                        archive="archived_sessions" in path.parts,
                        calls=calls,
                        _account=s["account"],
                    )
                )
            if s["rates"]:
                for ts, plan, windows, signature, account in s["rates"]:
                    if signature and any(signature in all_sigs[a] for a in ancestors):
                        continue
                    samples.append((ts, plan, windows, account))
        return sessions, samples, stats


def merge_copies(files, paths):
    """Prefer the most complete file on conflicts, append unique calls from other copies."""
    chosen = {}
    merged = conflicts = 0
    for path in reversed(paths):
        s = files[path]
        sid = s["sid"]
        if sid not in chosen:
            chosen[sid] = (path, s)
            continue
        best, base = chosen[sid]
        calls = list(base["calls"])
        by_time = {(c[0], c[9], tuple(c[4:9])) for c in calls}
        slots = {(c[0], c[9]): c for c in calls}
        for c in s["calls"]:
            key = c[0], c[9], tuple(c[4:9])
            if key in by_time:
                continue
            peer = slots.get(key[:2])
            if peer and c[9] and peer[1] == c[1]:
                conflicts += 1
                continue
            merged += 1
            calls.append(c)
        rates = {json.dumps(r): r for r in s["rates"] + base["rates"]}
        chosen[sid] = (
            best,
            dict(
                base,
                calls=sorted(calls, key=lambda c: c[0]),
                rates=list(rates.values()),
            ),
        )
    return chosen, merged, conflicts
