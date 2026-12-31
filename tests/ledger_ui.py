"""Drive a complete backup round trip using the packaged local application."""

import csv
import os
from pathlib import Path
import tempfile
import zipfile
from playwright.sync_api import expect, sync_playwright
import ui


def run(browser, folder):
    home = folder / "fixture"
    log, total = ui.fixture(home)
    process, url = ui.start(folder, home)
    page = browser.new_page(
        viewport={"width": 1440, "height": 1000}, locale="zh-CN", accept_downloads=True
    )
    issues = []
    page.on("pageerror", lambda err: issues.append(str(err)))
    page.set_default_timeout(12000)

    def click(a):
        page.locator(
            f'dialog[open] [data-act="{a}"],body:not(:has(dialog[open])) main [data-act="{a}"]'
        ).first.click()

    def screen(a):
        expect(page.locator("dialog")).to_contain_text(a)

    def check():
        for width in [320, 390, 768, 1440]:
            page.set_viewport_size(dict(width=width, height=1000))
            assert page.evaluate(
                "document.documentElement.scrollWidth<=innerWidth && document.querySelector('dialog').scrollWidth<=document.querySelector('dialog').clientWidth+2"
            ), width

    try:
        page.goto(url + "#settings")
        click("vault")
        screen("保留策略")
        check()
        page.locator("#copies").fill("3")
        click("saveBook")
        page.wait_for_selector("dialog", state="hidden")
        assert ui.get(url, "pulse")["settings"]["copies"] == 3
        click("vault")
        screen("保留策略")
        page.mouse.move(0, 0)
        page.wait_for_selector("#toast.visible", state="hidden")
        if ui.IMAGES:
            page.screenshot(path=ui.IMAGES / "14.png")
        click("health")
        screen("完整性检查通过")
        click("vault")
        click("backup")
        screen("备份完成")
        click("close")
        click("vault")
        click("backupList")
        screen("手动")
        check()
        with page.expect_download() as dl:
            click("exportZip")
        out = folder / "private.zip"
        dl.value.save_as(out)
        with zipfile.ZipFile(out) as z:
            assert z.testzip() is None and len(z.namelist()) == 4
        click("vault")
        with page.expect_file_chooser() as chooser:
            click("pickZip")
        chooser.value.set_files(out)
        screen("备份已导入")
        click("backupList")
        screen("已导入")
        click("merge")
        click("confirmMerge")
        screen("新增 0 条")
        click("close")
        click("calendar")
        screen("模型价格日历")
        check()
        page.locator("[data-sel=calendarModel]").select_option("gpt-6.3-astra")
        page.locator("#effective").fill("2026-01-01")
        for i, price in enumerate([3, 1, 7]):
            page.locator(f'[data-rate="{i}"]').fill(str(price))
        click("saveDate")
        page.wait_for_selector("dialog", state="hidden")
        assert ui.get(url, "pulse")["settings"]["priceHistory"]["gpt-6.3-astra"] == {
            "2026-01-01": [3, 1, 7]
        }
        click("labels")
        screen("显示名称")
        page.locator("dialog [data-name]").first.fill("示例项目")
        click("saveLabels")
        page.wait_for_selector("dialog", state="hidden")
        assert "示例项目" in ui.get(url, "pulse")["settings"]["projectLabels"].values()
        click("anonymousExport")
        page.wait_for_selector("[data-act=anonymousExport].chosen")
        page.locator('a[href="#projects"]').click()
        page.wait_for_selector(".record")
        with page.expect_download() as dl:
            click("export")
        csv_path = folder / "details.csv"
        dl.value.save_as(csv_path)
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))[1:]
        assert sum(int(r[16]) for r in rows) == total
        assert all(all(not r[k] for k in (1, 2, 3, 4, 6, 8, 9, 19)) for r in rows)
        log.rename(folder / "offline.txt")
        ui.post(url, "scan")
        page.locator('a[href="#settings"]').click()
        click("vault")
        click("history")
        screen("条源记录")
        click("discard")
        click("confirmDiscard")
        page.wait_for_selector("dialog", state="hidden")
        assert ui.get(url, "data")["stats"]["records"] < len(rows)
        assert not issues, issues
        print(
            "Ledger UI passed: sizing, backup ZIP, merge, dated prices, aliases, private export and selective removal."
        )
    finally:
        page.close()
        ui.stop(process, url)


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
