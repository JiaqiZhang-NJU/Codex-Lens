"""Isolated task board, task bill, snapshot consistency and privacy regression."""

from datetime import timedelta
import csv
import os
from pathlib import Path
import tempfile
import time
from playwright.sync_api import sync_playwright, expect
import ui


def fixture(home):
    root = home / "sessions"
    root.mkdir(parents=True)
    start = ui.NOW.replace(microsecond=0) - timedelta(minutes=92)

    def new(sid, parent=""):
        return ui.record(
            start - timedelta(days=10),
            "session_meta",
            dict(
                id=sid,
                auth_mode="chatgpt",
                model_provider="openai",
                account_id="example-only",
                cwd="C:/demo/Atlas Studio",
                parent_thread_id=parent,
            ),
        )

    def turn(t, name, fast=False, model=None):
        return ui.record(
            t,
            "turn_context",
            dict(
                turn_id=name,
                effort="medium" if fast else "high",
                model=model or ("gpt-6.2-sol" if fast else "gpt-6.3-astra"),
            ),
        )

    def call(t, i, c, o, quota=None):
        event = dict(
            type="token_count", info=dict(last_token_usage=ui.tokens(i, c, o, o // 2))
        )
        if quota is not None:
            event["rate_limits"] = dict(
                plan_type="pro",
                limit_id="codex",
                primary=dict(
                    window_minutes=10080,
                    resets_at=int(start.timestamp()) + 86400 * 4,
                    used_percent=quota,
                ),
            )
        return ui.record(t, "event_msg", event)

    data = new("root")
    for j in range(18, 0, -1):
        t = start - timedelta(hours=j * 12)
        data += turn(t, "history" + str(j), j % 2 == 0)
        for k in range(8 + j):
            data += call(
                t + timedelta(minutes=k), 22000 + j * 900, 14000 + j * 900, 2000
            )
    data += turn(start, "develop")
    total = 0
    for k in range(40):
        i = 32000 + 350 * k + (20000 if k >= 20 else 0)
        c = int(i * (0.45 if k == 20 else 0.93))
        data += call(
            start + timedelta(minutes=k * 2), i, c, 2000, round(31 + k * 3.2 / 39, 2)
        )
        total += i + 2000
    log = root / "rollout-atlas.jsonl"
    log.write_bytes(data)
    sub = new("worker", "root") + turn(start, "child-turn", True)
    for k in range(9):
        sub += call(start + timedelta(minutes=k * 3 + 5), 47000, 42000, 1100)
        total += 48100
    (root / "rollout-child.jsonl").write_bytes(sub)
    (root / "rollout-none.jsonl").write_bytes(
        new("no-turn")
        + turn(start, "", model="no-known-price")
        + call(start - timedelta(hours=1), 100, 60, 40)
    )
    return log, total, call(start + timedelta(minutes=80), 51200, 46800, 800, 34.6)


def run(browser, folder):
    home = folder / "fixture"
    if not ui.LIVE:
        log, total, extra = fixture(home)
    proc, url = ui.start(folder, None if ui.LIVE else home)
    page = browser.new_page(
        viewport=dict(width=1440, height=1000), locale="zh-CN", accept_downloads=True
    )
    page.set_default_timeout(20000)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def click(a):
        page.locator(
            f'dialog[open] [data-act="{a}"],body:not(:has(dialog[open])) main [data-act="{a}"]'
        ).first.click()

    def close():
        click("close")
        page.wait_for_selector("dialog", state="hidden")

    def filename(a, name):
        with page.expect_download() as download:
            click(a)
        local = folder / name
        download.value.save_as(local)
        return local

    def layout():
        for theme in ["dark", "light"]:
            page.evaluate("k=>document.documentElement.dataset.theme=k", theme)
            for width in (320, 390, 768, 1440):
                page.set_viewport_size(dict(width=width, height=1000))
                assert page.evaluate(
                    "document.documentElement.scrollWidth<=innerWidth && [...document.querySelectorAll('dialog[open],.dlgBody,.bill,.taskIntro')].every(e=>e.scrollWidth<=e.clientWidth+2)"
                ), (theme, width)

    try:
        deadline = time.monotonic() + 120
        while not ui.get(url, "pulse")["rev"]:
            assert time.monotonic() < deadline, "scan timeout"
            time.sleep(0.1)
        page.goto(url + ("#settings" if ui.LIVE else "#tasks"))
        if ui.LIVE:
            click("privacy")
            page.wait_for_selector("[data-act=privacy].chosen")
            page.locator('a[href="#tasks"]').click()
        page.wait_for_selector(".taskName")
        expect(page.locator(".taskIntro")).to_contain_text("已核对")
        layout()
        page.locator(".taskName").first.click()
        page.wait_for_selector(".bill")
        layout()
        if ui.LIVE:
            assert not errors, errors
            print(
                "Read-only task list, live reconciliation, task detail and layout verified."
            )
            return
        bill = page.locator(".bill")
        expect(bill).to_contain_text(f"{total:,}")
        expect(bill).to_contain_text("按时间推断")
        expect(bill).to_contain_text("缓存下降")
        expect(bill).to_contain_text("上下文增长")
        expect(bill).to_contain_text("3.2 个百分点")
        # A call has a cost but no aggregate counts. Verify its own amount.
        amounts = page.locator(".taskCalls tbody tr td:last-child")
        expect(amounts).to_have_count(30)
        expect(amounts.first).to_have_text("$0.1098")
        displayed = amounts.all_text_contents()
        expect(page.locator(".peerRows tbody tr")).to_have_count(2)
        click("taskEdit")
        page.locator("#taskName").fill("开发并发布 Atlas Studio")
        page.locator("#taskTags").fill("开发，测试，发布")
        click("taskCommit")
        page.wait_for_selector("dialog", state="hidden")
        expect(page.locator(".taskName").first).to_have_text("开发并发布 Atlas Studio")
        page.locator(".taskName").first.click()
        expect(bill).to_contain_text("开发")
        page.wait_for_selector("#toast.visible", state="hidden")
        page.mouse.move(0, 0)
        if ui.IMAGES:
            page.screenshot(path=ui.IMAGES / "16.png")
        taskfile = filename("taskReport", "bill.txt").read_text(encoding="utf-8-sig")
        assert (
            str(total) in taskfile
            and "开发并发布 Atlas Studio" in taskfile
            and "缓存下降" in taskfile
        )
        with log.open("ab") as f:
            f.write(extra)
        ui.post(url, "scan")
        page.wait_for_selector("#snapshotNote", state="visible")
        page.locator("[data-act=taskPage][data-value='2']").click()
        expect(page.locator(".taskCalls tbody tr")).to_have_count(19)
        displayed.extend(amounts.all_text_contents())
        path = filename("exportDetail", "task.csv")
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))[1:]
        assert len(rows) == 49 and sum(int(r[16]) for r in rows) == total
        # Both pages and the CSV must use the same prices and snapshot.
        for shown, row in zip(displayed, rows, strict=True):
            assert (
                shown.startswith("$")
                and abs(float(shown[1:]) - float(row[17])) <= 0.00005001
            ), (shown, row[17])
        click("taskReload")
        expect(bill).to_contain_text(f"{total + 52000:,}")
        close()
        page.locator(".taskIntro [data-act=taskBill]").click()
        expect(bill).to_contain_text("没有轮次标识")
        expect(page.locator(".taskCalls tbody tr")).to_have_count(1)
        expect(amounts).to_have_text("未计价")
        expect(page.locator(".taskModels tbody tr td:last-child")).to_have_text(
            "未计价"
        )
        close()
        for i in [0, 1]:
            page.locator(".taskPick").nth(i).check()
        click("taskMerge")
        page.locator("#taskName").fill("完整交付 <演示>")
        click("taskCommit")
        expect(page.locator(".taskName").first).to_have_text("完整交付 <演示>")
        expect(page.locator(".tasks")).to_contain_text("已合并 2 项")
        expect(page.locator(".taskIntro")).to_contain_text("已核对")
        page.locator("#search").fill("发布")
        expect(page.locator(".taskName")).to_have_count(1)
        page.locator(".taskName").first.click()
        click("taskSplit")
        click("taskCommit")
        expect(page.locator(".taskIntro")).to_contain_text("19 个任务")
        page.locator('a[href="#settings"]').click()
        click("anonymousExport")
        page.wait_for_selector("[data-act=anonymousExport].chosen")
        page.locator('a[href="#tasks"]').click()
        page.locator(".taskName").first.click()
        report = filename("taskReport", "private.txt").read_text(encoding="utf-8-sig")
        assert all(
            k not in report
            for k in ("开发", "Atlas", "演示", "gpt-", "发布", "root", "child-turn")
        )
        assert "已隐藏" in report
        with filename("exportDetail", "private.csv").open(
            encoding="utf-8-sig", newline=""
        ) as f:
            rows = list(csv.reader(f))[1:]
        assert len(rows) == 50 and all(
            not row[1] and not row[2] and not row[4] for row in rows
        )
        click("taskAll")
        expect(bill).to_contain_text("全部历史")
        assert not errors, errors
        print(
            "Task budget, timeline, role links, unassigned calls, live snapshot CSV, labels, merging and anonymous reports verified."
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
