"""Isolated maintenance tests against the Windows release executable."""

from pathlib import Path
from datetime import datetime, timedelta, timezone
import json
import tempfile
import subprocess
import urllib.request as net
import gzip
import time
import sys
import zstandard as zstd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_database import line, item
from contextlib import contextmanager


@contextmanager
def app(root):
    ready = root / ("status" + str(time.time_ns()) + ".json")
    exe = Path(sys.argv[1]).resolve()
    p = subprocess.Popen(
        [
            exe,
            "--no-open",
            "--home",
            root / "h",
            "--data",
            root / "data",
            "--ready",
            ready,
            "--idle",
            "60",
        ],
        cwd=root,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    for i in range(400):
        if ready.exists():
            break
        time.sleep(0.05)
    url = json.loads(ready.read_bytes())["url"]

    def req(route, data=None):
        hdr = {
            "Origin": url.rstrip("/").rsplit("/", 1)[0],
            "X-Lens": "1",
            "Content-Type": "application/json",
        }
        with net.urlopen(
            net.Request(
                url + route,
                headers=hdr,
                data=(json.dumps(data).encode() if data is not None else None),
            ),
            timeout=15,
        ) as r:
            z = r.read()
            if r.headers.get("Content-Encoding") == "gzip":
                z = gzip.decompress(z)
            return json.loads(z)

    try:
        for i in range(400):
            if req("pulse")["rev"]:
                break
            time.sleep(0.05)
        yield req
    finally:
        req("exit", {})
        p.wait(15)


def waitfor(test):
    for i in range(180):
        if test():
            return
        time.sleep(0.05)
    raise RuntimeError("timeout")


t = datetime.now(timezone.utc) - timedelta(hours=1)


def records(num, start="root"):
    return (
        line(t, "session_meta", id=start, model_provider="openai", cwd="C:/test")
        + line(t, "turn_context", model="gpt-test", turn_id="t")
        + b"".join(item(t + timedelta(seconds=i)) for i in range(num))
    )


z = zstd.ZstdCompressor()
with tempfile.TemporaryDirectory() as td:
    root = Path(td)
    log = root / "h" / "archived_sessions" / "fixture.jsonl.zst"
    log.parent.mkdir(parents=True)
    raw = z.compress(records(65))
    log.write_bytes(raw)
    with app(root) as req:
        assert req("health", {})["total"] == 7150
        log.write_bytes(b"not valid compressed data")
        req("scan", {})
        waitfor(lambda: bool(req("data")["stats"]["errors"]))
        assert req("health", {})["rows"] == 65
        outcome = req("repair", {})
        assert outcome["safety"] and not outcome["ok"] and outcome["total"] == 7150
        assert not outcome["installed"]
        issues = req("sources", {})
        assert issues["issues"] == 1
        assert req("drill", {"id": outcome["safety"]})["restored"]["rows"] == 65
        again = req("retrySource", {"id": issues["items"][0]["id"]})
        assert not again["installed"] and again["after"]["total"] == 7150
        req("restore", {"id": outcome["safety"]})
        for name in ("clear", "rebuild"):
            before = len(req("backups"))
            r = req(name, {})
            assert r["safety"] and len(req("backups")) == before + 1
            assert not r["ok"] and r["rows"] == 65
            assert req("health", {})["total"] == 7150
    with app(root) as req:
        assert req("health", {})["rows"] == 65
        log.write_bytes(raw)
        req("scan", {})
        waitfor(lambda: not req("data")["stats"]["errors"])
        result = req("health", {})
        assert result["ok"] and result["total"] == 7150
        print("Source failure, backup, rebuild, repair, resume and restart checked.")
