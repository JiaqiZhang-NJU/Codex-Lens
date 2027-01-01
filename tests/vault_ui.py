"""v1.7 staged maintenance, encrypted portable backup and CSV controls."""

import csv
import os
from pathlib import Path
import tempfile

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

    def upload(backup, word):
        with page.expect_file_chooser() as chooser:
            click("pickZip")
        chooser.value.set_files(backup)
        screen("解锁备份")
        page.locator("#secret").fill(word)
        click("openLocked")

    try:
        page.goto(url + "#settings")
        click("privateMode")
        page.wait_for_selector("[data-act=privateMode].chosen")
        pref = ui.get(url, "pulse")["settings"]
        assert pref["anonymousExport"] and pref["hideNames"]
        click("fields")
        check()
        click("fieldsSafe")
        click("fieldsSave")
        page.wait_for_selector("dialog", state="hidden")
        click("csvPreview")
        screen("总 Token")
        assert "项目目录" not in page.locator("pre").inner_text()
        click("close")
        click("vault")
        click("inspect")
        screen("数据异常中心")
        assert str(folder) not in page.locator("dialog").inner_text()
        check()
        page.locator("#sourceQuery").fill("xyzzy")
        screen("没有符合条件")
        page.locator("#sourceQuery").fill("")
        click("retryOne")
        click("confirmRetry")
        screen("已完成读取与复核")
        click("vault")
        click("changes")
        screen("撤销最近一次")
        check()
        click("chooseBackup")
        with page.expect_navigation(wait_until="domcontentloaded"):
            click("restore")
        page.wait_for_selector("[data-act=privateMode].chosen")
        click("vault")
        screen("恢复备份")
        check()
        page.mouse.move(0, 0)
        page.wait_for_selector("#toast.visible", state="hidden")
        ui.save(page, "17")
        click("backupList")
        click("drill")
        screen("恢复演练通过")
        check()
        click("backupList")
        click("secure")
        check()
        secret = "Example 17 demo 备份"
        page.locator("#secret").fill(secret)
        page.locator("#secretAgain").fill(secret)
        with page.expect_download() as dl:
            click("saveLocked")
        out = folder / "copy.clens"
        dl.value.save_as(out)
        data = out.read_bytes()
        assert data[:8] == b"CLENS01!" and b"settings.json" not in data
        assert secret.encode() not in data and not dl.value.suggested_filename.endswith(
            ".zip"
        )
        screen("加密备份已导出")
        n = len(ui.get(url, "backups"))
        click("vault")
        upload(out, "wrong credential")
        screen("口令错误")
        assert len(ui.get(url, "backups")) == n
        damaged = folder / "damaged.clens"
        damaged.write_bytes(data[:-1] + bytes([data[-1] ^ 1]))
        click("vault")
        upload(damaged, secret)
        screen("口令错误")
        assert len(ui.get(url, "backups")) == n
        click("vault")
        upload(out, secret)
        screen("备份已导入")
        assert len(ui.get(url, "backups")) == n + 1
        click("backupList")
        screen("已导入")
        click("drill")
        screen("恢复演练通过")
        click("close")
        page.locator('a[href="#projects"]').click()
        page.wait_for_selector(".record")
        assert "C:/demo" not in page.locator("main").inner_text()
        with page.expect_download() as dl:
            click("export")
        csv_path = folder / "actual.csv"
        dl.value.save_as(csv_path)
        with csv_path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))
        assert len(rows[0]) == 7 and rows[0][5] == "总 Token"
        assert sum(int(r[5]) for r in rows[1:]) == total
        assert not issues, issues
        print(
            "Source diagnosis, selective rebuild, undo, recovery drill, sealed export, invalid passphrase, tamper detection and private CSV verified."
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
