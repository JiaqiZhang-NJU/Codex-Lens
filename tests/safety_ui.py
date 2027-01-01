"""Concurrent panels use the strictest export policy and detect conflicting saves."""

from pathlib import Path
import time
import tempfile
import os
import csv
import ui
import task_ui
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as pw, tempfile.TemporaryDirectory() as d:
    tmp = Path(d)
    home = tmp / "home"
    task_ui.fixture(home)
    proc, url = ui.start(tmp, home)
    try:
        for _ in range(400):
            if ui.get(url, "pulse")["rev"]:
                break
            time.sleep(0.05)
        b = pw.chromium.launch(
            headless=True,
            **(
                {"executable_path": os.environ["LENS_BROWSER"]}
                if os.environ.get("LENS_BROWSER")
                else {"channel": "msedge"}
            ),
        )
        errors = []
        c = b.new_context(locale="zh-CN", accept_downloads=True)

        def tab(page):
            a = c.new_page()
            a.set_default_timeout(20000)
            a.on("pageerror", lambda ex: errors.append(str(ex)))
            a.goto(url + "#" + page)
            return a

        one = tab("tasks")
        one.locator(".taskName").first.click()
        one.wait_for_selector(".bill")

        def export(where, s):
            with where.expect_download() as req:
                where.locator("dialog [data-act=exportDetail]").click()
            req.value.save_as(tmp / (s + ".csv"))
            with (tmp / (s + ".csv")).open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))[1:]
            with where.expect_download() as req:
                where.locator("dialog [data-act=taskReport]").click()
            req.value.save_as(tmp / (s + ".txt"))
            txt = (tmp / (s + ".txt")).read_text(encoding="utf-8-sig")
            assert len(rows) == 49 and all(
                not r[j] for r in rows for j in (1, 2, 3, 4, 6, 8, 9, 19)
            ), s
            assert (
                "Atlas Studio" not in txt
                and "gpt-" not in txt
                and "已隐藏" in txt
                and "Release task" not in txt
            ), s

        editor = tab("tasks")
        editor.locator(".taskName").first.click()
        editor.locator("dialog [data-act=taskEdit]").click()
        editor.locator("#taskName").fill("Release task")
        two = tab("settings")
        two.locator("[data-act=anonymousExport]").first.click()
        two.wait_for_selector("[data-act=anonymousExport].chosen")

        export(one, "old")
        editor.locator("dialog [data-act=taskCommit]").click()
        expect(editor.locator(".taskName").first).to_have_text("Release task")
        settings = ui.get(url, "pulse")["settings"]
        assert settings["anonymousExport"] and settings["taskNotes"]
        three = tab("tasks")
        three.locator(".taskName").first.click()
        three.wait_for_selector(".bill")
        export(three, "new")
        # Two competing edits to the same field cannot silently overwrite.
        for page in (three, editor):
            if page == editor:
                page.locator(".taskName").first.click()
            page.locator("dialog [data-act=taskEdit]").click()
            page.locator("#taskName").fill("First" if page == three else "Second")
        three.locator("dialog [data-act=taskCommit]").click()
        expect(three.locator(".taskName").first).to_have_text("First")
        editor.locator("dialog [data-act=taskCommit]").click()
        expect(editor.locator("#toast")).to_contain_text("未覆盖")
        settings = ui.get(url, "pulse")["settings"]
        assert (
            settings["anonymousExport"]
            and list(settings["taskNotes"].values())[0]["name"] == "First"
        )
        assert not errors, errors
        b.close()
        print(
            "Old and new bill exports anonymized. Independent saves merged, conflicting edit rejected."
        )
    finally:
        ui.stop(proc, url)
