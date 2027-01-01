"""Issued predictions, calibration and two independent quota windows."""

from datetime import timedelta
import os
from pathlib import Path
import json
from datetime import datetime
import forecast_ui
import tempfile
import time
from playwright.sync_api import expect, sync_playwright
import ui


def fixture(home):
    forecast_ui.fixture(home)
    path = home / "sessions" / "rollout-trial.jsonl"
    lines = []
    for line in path.read_text(encoding="utf8").splitlines():
        row = json.loads(line)
        lim = row["payload"].get("rate_limits")
        if lim:
            t = datetime.fromisoformat(row["timestamp"])
            elapsed = (t - ui.NOW).total_seconds() / 3600
            if elapsed >= -36:
                lim["secondary"] = dict(
                    window_minutes=10080,
                    used_percent=round(64 + 0.42 * elapsed, 2),
                    resets_at=int((ui.NOW + timedelta(hours=114)).timestamp()),
                )
        lines.append(json.dumps(row) + "\n")
    path.write_text("".join(lines), encoding="utf8")


def run(browser, folder):
    home = folder / "fixture"
    fixture(home)
    proc, url = ui.start(folder, home)
    page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(25000)
    try:
        deadline = time.monotonic() + 45
        while not ui.get(url, "pulse")["rev"]:
            assert time.monotonic() < deadline
            time.sleep(0.1)
        page.goto(url + "#quota")
        page.locator('[data-act=window][data-value="300"]').click()
        expect(page.locator("#trajectory")).to_contain_text("独立历史周期")
        expect(page.locator("#accuracy")).to_contain_text("1 条实时记录")
        expect(page.locator("#accuracy")).to_contain_text("待核对")
        expect(page.locator("#combined")).to_contain_text("各自预留 10")
        page.locator('[data-act=quotaScene][data-value="heavy"]').click()
        expect(page.locator("#combined")).to_contain_text("活跃 8 小时")
        expect(page.locator("#combined")).to_contain_text("预留 15")
        page.locator('[data-act=forecastSet][data-value="past"]').click()
        expect(page.locator("#accuracy")).to_contain_text("历史重算")
        for horizon in ("three", "end", "one"):
            page.locator(
                '[data-act=forecastHorizon][data-value="' + horizon + '"]'
            ).click()
            expect(page.locator("#accuracy .evFacts")).to_contain_text("可核对周期")
        page.locator("#accuracy summary").click()
        expect(page.locator(".modelAudit tbody tr")).to_have_count(7)
        for theme in ("dark", "light"):
            page.evaluate("x=>document.documentElement.dataset.theme=x", theme)
            for w in (320, 390, 768, 1440):
                page.set_viewport_size(dict(width=w, height=1000))
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth && [...document.querySelectorAll('#trajectory,#combined,#accuracy')].every(el=>el.scrollWidth<=el.clientWidth+2)"
                ), w
        page.mouse.move(0, 0)
        page.locator("#accuracy summary").click()
        page.wait_for_selector("#toast.visible", state="hidden")
        page.evaluate(
            "scrollTo(0,document.querySelector('#trajectory').getBoundingClientRect().top+scrollY-16)"
        )
        ui.save(page, "18")
        page.locator('[data-act=forecastSet][data-value="issued"]').click()
        expect(page.locator("#accuracy")).to_contain_text("待核对")
        page.locator('[data-act=window][data-value="10080"]').click()
        expect(page.locator("#trajectory")).to_contain_text("暂不报区间")
        ui.stop(proc, url)
        proc, url = ui.start(folder, home)
        page.goto(url + "#quota")
        page.locator('[data-act=window][data-value="300"]').click()
        expect(page.locator("#accuracy")).to_contain_text("1 条实时记录")
        assert not errors, errors
        print(
            "Saved live forecasts survive restart, replay is isolated, weekly and short quota planner verified."
        )
    finally:
        page.close()
        ui.stop(proc, url)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
        opts = (
            {"executable_path": os.environ["LENS_BROWSER"]}
            if os.environ.get("LENS_BROWSER")
            else {"channel": "msedge"}
        )
        browser = pw.chromium.launch(headless=True, **opts)
        try:
            run(browser, Path(d))
        finally:
            browser.close()
