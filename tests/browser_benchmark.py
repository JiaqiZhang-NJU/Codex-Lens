"""Repeatable end-to-end comparison with the same warmed fixture and Chromium binary."""

from pathlib import Path
import sys
import json
import os
import time
import statistics
import subprocess
import urllib.request
from playwright.sync_api import sync_playwright, expect

root = Path(sys.argv[1]).resolve()
exe = Path(sys.argv[2]).resolve()
old = "--legacy" in sys.argv
cache = root / ("data12" if old else "data13-final")
meta = json.loads((root / "fixture.json").read_bytes())
assert (cache / "usage.db").is_file() and meta["records"] == 1000000
ready = root / ("ui-ready-" + str(time.time_ns()) + ".json")
clock = time.perf_counter


def post(url, key):
    req = urllib.request.Request(
        url + key,
        data=b"{}",
        headers={"Origin": url.rstrip("/").rsplit("/", 1)[0], "X-Lens": "1"},
    )
    with urllib.request.urlopen(req, timeout=10) as response:
        assert response.status == 200


def run(browser):
    prefs = cache / "view.json"
    if prefs.exists():
        prefs.rename(ready.with_suffix(".prefs"))
    p = None
    errors = []
    page = browser.new_page(viewport={"width": 1440, "height": 960}, locale="zh-CN")
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(45000)
    try:
        start = clock()
        p = subprocess.Popen(
            [
                exe,
                "--idle",
                "100",
                "--data",
                cache,
                "--home",
                root / "codex",
                "--no-open",
                "--ready",
                ready,
            ],
            cwd=root,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        while not ready.exists():
            assert p.poll() is None and clock() - start < 45
            time.sleep(0.01)
        url = json.loads(ready.read_bytes())["url"]
        page.goto(url)
        page.wait_for_selector(".kpi")
        page.wait_for_selector(".bar")
        print(
            "Warm launch to rendered 14-day chart s",
            round(clock() - start, 3),
            flush=True,
        )
        print("14-day total", page.locator(".plothead b").inner_text(), flush=True)

        def activate(a):
            page.locator("[data-act=" + a + "]").first.click()

        def end_frame():
            page.evaluate(
                "() => new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(()=>r(true))))"
            )

        def select(route, wait):
            tic = clock()
            page.evaluate("(r)=>{location.hash=r}", route)
            page.locator(wait).first.wait_for(state="visible")
            end_frame()
            return 1000 * (clock() - tic)

        values = {k: [] for k in ["projects", "sessions", "reports", "overview"]}
        for _ in range(5):
            for route, wait in [
                (
                    "projects",
                    "#results .record[data-key=project]",
                ),
                (
                    "sessions",
                    "#results .record[data-key=root]",
                ),
                ("reports", "table.details tbody tr"),
                ("overview", ".kpi"),
            ]:
                values[route].append(select(route, wait))
        print(
            "Median 14-day UI transitions ms",
            {k: round(statistics.median(v), 2) for k, v in values.items()},
            flush=True,
        )
        activate("range")
        page.locator("[data-act=period][data-value=all]").click()
        total = f"{meta['total']:,}"
        expect(page.locator(".plothead b")).to_have_text(total, timeout=30000)
        print("All history matched", total, flush=True)
        page.locator(".bar").last.click()
        page.wait_for_selector("dialog table.details")
        assert page.locator("dialog tbody tr").count() == 30
        page.locator('dialog [data-act=dialogPage][data-value="2"]').click()
        expect(page.locator("dialog .pager span")).to_contain_text("2 / ")
        print("History and pagination checked", flush=True)
        assert not errors, errors
    finally:
        page.close()
        if p and p.poll() is None:
            if ready.exists():
                post(json.loads(ready.read_bytes())["url"], "exit")
            p.wait(timeout=110)
        ready.unlink(missing_ok=True)
        if ready.with_suffix(".prefs").exists():
            ready.with_suffix(".prefs").replace(prefs)


if __name__ == "__main__":
    with sync_playwright() as pw:
        opts = {}
        if os.environ.get("LENS_BROWSER"):
            opts["executable_path"] = os.environ["LENS_BROWSER"]
        elif os.name == "nt":
            opts["channel"] = "msedge"
        browser = pw.chromium.launch(headless=True, **opts)
        try:
            run(browser)
        finally:
            browser.close()
