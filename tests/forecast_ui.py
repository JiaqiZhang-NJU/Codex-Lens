"""Exercise personalized forecasts in a disposable local profile."""

from datetime import timedelta
import os
from pathlib import Path
from random import Random
import tempfile
import time
from playwright.sync_api import expect, sync_playwright
import ui


def fixture(root):
    active = root / "sessions"
    active.mkdir(parents=True)
    rng = Random(948)
    with (active / "rollout-trial.jsonl").open("wb") as f:
        f.write(
            ui.record(
                ui.NOW - timedelta(days=41),
                "session_meta",
                dict(
                    id="demo-forecast",
                    model_provider="openai",
                    creator_account_id="example",
                    cwd="C:/demo/Studio",
                ),
            )
        )
        f.write(
            ui.record(
                ui.NOW - timedelta(days=41),
                "turn_context",
                dict(model="gpt-6.3-astra", effort="high", turn_id="example"),
            )
        )
        n = 0
        for i in range(40, -1, -1):
            start = ui.NOW.replace(microsecond=0) - timedelta(days=i, hours=2)
            reset = int((start + timedelta(hours=5)).timestamp())
            total = 0
            factor = (0.63, 0.81, 1.26, 1.34)[i % 4] if i else 1.24
            for k in range(31 if i else 13):
                t = start + timedelta(minutes=k * 10)
                if k:
                    total += (
                        factor
                        * [12, 22, 25, 18, 20][(k - 1) // 6]
                        * rng.uniform(0.8, 1.2)
                        / 6
                    )
                n += 1
                lim = dict(
                    limit_id="codex",
                    primary=dict(
                        window_minutes=300,
                        used_percent=min(100, round(total, 1)),
                        resets_at=reset,
                    ),
                    plan_type="pro",
                )
                info = dict(
                    last_token_usage=ui.tokens(100, 60, 10, 5),
                    total_token_usage=ui.tokens(n * 100, n * 60, n * 10, n * 5),
                )
                f.write(
                    ui.record(
                        t,
                        "event_msg",
                        dict(type="token_count", info=info, rate_limits=lim),
                    )
                )
                if total >= 100:
                    break


def run(browser, folder):
    home = folder / "fixture"
    fixture(home)
    proc, url = ui.start(folder, home)
    page = browser.new_page(viewport={"width": 1440, "height": 1000}, locale="zh-CN")
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(12000)
    try:
        # Wait for indexing and validate the fixture independently from the UI.
        deadline = time.monotonic() + 60
        while True:
            pulse = ui.get(url, "pulse")
            assert not pulse["error"], pulse["error"]
            if pulse["rev"]:
                break
            assert time.monotonic() < deadline, "initial scan timed out"
            time.sleep(0.1)
        window = ui.get(url, "data")["quotas"][0]["windows"][0]
        assert window["minutes"] == 300 and not window.get("invalid"), window
        page.goto(url + "#quota")
        try:
            page.wait_for_selector("#personal", timeout=30000)
        except Exception:
            print("Quota page:", errors, page.locator("body").inner_text()[:450])
            raise
        expect(page.locator(".profiles strong")).to_have_count(3)
        expect(page.locator(".pairs>div")).to_have_count(16)
        expect(page.locator(".slotRow i")).to_have_count(48)
        expect(page.locator(".quotaFacts")).not_to_contain_text("暂无对照")
        expect(page.locator(".personal").last).to_contain_text("Brier")
        page.locator("#spend").fill("8")
        page.locator("#keep").fill("10")
        expect(page.locator("#planResult")).to_contain_text("按计划可达目标")
        page.locator("#spend").fill("80")
        expect(page.locator("#planResult")).to_contain_text("还需少用")
        page.locator("#spend").fill("12")
        expect(page.locator("#spendText")).to_have_text("12.0%")
        for theme in ["dark", "light"]:
            page.evaluate("(x)=>document.documentElement.dataset.theme=x", theme)
            for width in [320, 390, 768, 1440]:
                page.set_viewport_size(dict(width=width, height=1000))
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth && [...document.querySelectorAll('.personal')].every(el=>el.scrollWidth<=el.clientWidth+2)"
                ), width
        page.mouse.move(0, 0)
        page.locator("#spend").blur()
        assert page.evaluate(
            "document.querySelector('.levels').clientHeight>120 && getComputedStyle(document.querySelector('.quotaFacts>div')).display==='block'"
        )
        page.evaluate(
            "scrollTo(0,document.querySelector('#personal').getBoundingClientRect().top + scrollY-16)"
        )
        page.wait_for_selector("#toast.visible", state="hidden")
        if ui.IMAGES:
            page.screenshot(path=ui.IMAGES / "15.png")
        assert not errors, errors
        print(
            "Personal forecasts, held-out points, weekday profiles, three usage scenarios and interactive reserve verified."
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
