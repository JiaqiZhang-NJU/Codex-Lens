"""Benchmark the Windows binary against a generated, isolated fixture. Requires psutil."""

import gzip
import json
from datetime import datetime, timedelta
import os
from pathlib import Path
from statistics import median
import subprocess
import sys
import time
from urllib.request import Request, urlopen
import psutil

ROOT = Path(sys.argv[1]).resolve()
EXE = Path(sys.argv[2]).resolve()
legacy = "--legacy" in sys.argv
meta = json.loads((ROOT / "fixture.json").read_bytes())
assert meta["records"] == 1000000 and EXE.is_file()
data = ROOT / ("data12" if legacy else "data13-final")
source = ROOT / "codex" / "sessions" / "demo-999.jsonl"
assert source.is_file()
perf = time.perf_counter


def req(path, body=None, raw=False):
    payload = json.dumps(body).encode() if body is not None else None
    headers = {"X-Lens": "1", "Origin": base.rstrip("/").rsplit("/", 1)[0]}
    with urlopen(Request(base + path, data=payload, headers=headers), timeout=90) as r:
        buf = r.read()
        if raw:
            return buf
        if r.headers.get("Content-Encoding") == "gzip":
            buf = gzip.decompress(buf)
        return json.loads(buf)


def launch():
    global base, proc
    ready = ROOT / f"ready-{time.time_ns()}.json"
    tic = perf()
    proc = subprocess.Popen(
        [
            EXE,
            "--idle",
            "0",
            "--no-open",
            "--data",
            data,
            "--home",
            ROOT / "codex",
            "--ready",
            ready,
        ],
        cwd=ROOT,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    while not ready.exists():
        assert proc.poll() is None and perf() - tic < 40
        time.sleep(0.01)
    base = json.loads(ready.read_bytes())["url"]
    ready.unlink()
    while perf() - tic < 600:
        p = req("pulse")
        if p["error"]:
            raise RuntimeError(p["error"])
        if p["rev"]:
            break
        time.sleep(0.02)
    assert p["rev"]
    return perf() - tic


def close():
    if proc.poll() is None:
        req("exit", {})
        proc.wait(timeout=30)


def sample():
    p = psutil.Process(proc.pid)
    tree = [p] + p.children(recursive=True)
    return sum(x.memory_info().rss for x in tree) / 1e6, sum(
        sum(x.cpu_times()[:2]) for x in tree
    )


def query(route="overview", days=14, **options):
    now = datetime.now()
    end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return dict(
        route=route,
        a=int((end - timedelta(days=days)).timestamp() * 1000),
        b=int(end.timestamp() * 1000),
        unit="day",
        now=int(now.timestamp() * 1000),
        **options,
    )


def measure():
    tic = perf()
    ready = launch()
    p = req("pulse")
    raw = req("data", raw=True)
    if not legacy:
        summary = json.loads(gzip.decompress(raw))
        assert summary["stats"]["records"] == meta["records"]
        page = req("query", query(client="overview-tab"))
    print(
        "warm indexed",
        round(ready, 4),
        "s; initial API response complete",
        round(perf() - tic, 4),
        "s",
        len(raw),
        "metadata response bytes",
        flush=True,
    )
    memory, cpu = sample()
    tic = perf()
    time.sleep(60)
    other, after = sample()
    print(
        "idle MB",
        memory,
        other,
        "CPU % of one core",
        round(100 * (after - cpu) / (perf() - tic), 4),
        flush=True,
    )
    if legacy:
        (ROOT / "legacy.gz").write_bytes(raw)
    else:
        for args in [
            query(),
            query("sessions", 30, key="id", sort="end"),
            query("projects", 90),
            query("models", 30, key="model"),
            query("reports", 366),
            query("overview", 14, filters={"model": "gpt-6.3-astra"}),
        ]:
            ms = []
            for i in range(25):
                tic = perf()
                reply = req("query", args)["full"]
                ms.append(1000 * (perf() - tic))
            if args["route"] == "reports":
                assert reply["summary"]["total"] == meta["total"], reply["summary"][
                    "total"
                ]
            print(
                args["route"],
                args.get("filters", ""),
                "p50/p95 ms",
                round(median(ms), 2),
                round(sorted(ms)[23], 2),
                flush=True,
            )
    orig = source.stat()
    if (
        source.is_symlink()
        or source.resolve().parent != (ROOT / "codex" / "sessions").resolve()
    ):
        raise ValueError("Unsafe fixture")
    t = datetime.fromisoformat(meta["start"]) + timedelta(seconds=30000000)
    event = dict(
        timestamp=t.isoformat(),
        type="event_msg",
        payload=dict(
            type="token_count",
            info=dict(last_token_usage=dict(input_tokens=200, output_tokens=50)),
        ),
    )
    try:
        tic = perf()
        with source.open("ab") as f:
            f.write(json.dumps(event).encode() + b"\n")
        req("scan", {})
        for _ in range(1200):
            pulse = req("pulse", raw=True)
            if json.loads(pulse)["rev"] > p["rev"]:
                break
            time.sleep(0.05)
        else:
            raise AssertionError("append failed")
        packet = req("data", raw=True)
        n = len(packet) + len(pulse)
        if not legacy:
            diff = req(
                "query", query(previous=page["token"], client="overview-tab"), raw=True
            )
            changes = json.loads(gzip.decompress(diff))
            assert "delta" in changes, changes.keys()
            assert (
                json.loads(gzip.decompress(packet))["stats"]["records"]
                == meta["records"] + 1
            )
            assert (
                req("query", query())["full"]["summary"]["total"]
                == page["full"]["summary"]["total"] + 250
            )
            n += len(diff)
        print("incremental bytes", n, "update s", round(perf() - tic, 4), flush=True)
        print("Disk bytes", (data / "usage.db").stat().st_size, flush=True)
    finally:
        close()
        with source.open("r+b") as f:
            f.seek(orig.st_size)
            if f.read() != json.dumps(event).encode() + b"\n":
                raise RuntimeError("Fixture changed. Keeping new records.")
            f.truncate(orig.st_size)
        os.utime(source, ns=(orig.st_atime_ns, orig.st_mtime_ns))


if __name__ == "__main__":
    proc = None
    try:
        print("Setup s", round(launch(), 3), flush=True)
        close()
        measure()
    finally:
        if proc and proc.poll() is None:
            close()
