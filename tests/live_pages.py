import os
import tempfile
import time
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
import ui

now = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=5)


def write(path, i, both=True):
    t = now + timedelta(seconds=i)
    w = dict(
        primary=dict(
            window_minutes=300,
            resets_at=int(now.timestamp()) + 14400,
            used_percent=11 + i / 10,
        ),
        limit_id="codex",
        plan_type="pro",
    )
    if both:
        w["secondary"] = dict(
            window_minutes=10080,
            resets_at=int(now.timestamp()) + 5 * 86400,
            used_percent=31 + i / 10,
        )
    with path.open("ab") as f:
        if i == 0:
            f.write(
                ui.record(
                    t,
                    "session_meta",
                    dict(
                        id="test-session-01",
                        cwd="C:/demo/app",
                        model_provider="openai",
                        creator_account_id="demo-account",
                    ),
                )
            )
            f.write(
                ui.record(
                    t,
                    "turn_context",
                    dict(model="gpt-6.3-astra", effort="medium", turn_id="demo-turn"),
                )
            )
        f.write(
            ui.record(
                t,
                "event_msg",
                dict(
                    type="token_count",
                    info=dict(last_token_usage=ui.tokens(100 + i, 10, 10, 1)),
                    rate_limits=w,
                ),
            )
        )


with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
    tmp = Path(d)
    root = tmp / "home"
    path = root / "sessions" / "demo.jsonl"
    path.parent.mkdir(parents=True)
    for i in range(65):
        write(path, i)
    p, url = ui.start(tmp, root)
    try:
        b = pw.chromium.launch(
            headless=True,
            **(
                {"executable_path": os.environ["LENS_BROWSER"]}
                if os.getenv("LENS_BROWSER")
                else {"channel": "msedge"}
            ),
        )
        page = b.new_page(accept_downloads=True, locale="zh-CN")
        page.set_default_timeout(6000)
        page.goto(url + "#sessions")
        page.locator(".record").first.click()
        cells = page.locator("dialog .details tbody tr td:nth-child(7)")
        expect(cells).to_have_count(30)
        batch = cells.all_inner_texts()
        print("Page 1:", page.locator("dialog .pager").inner_text(), len(batch))
        print(
            "Quota before",
            [w["minutes"] for w in ui.get(url, "data")["quotas"][0]["windows"]],
        )
        write(path, 65, False)
        ui.post(url, "scan")
        for _ in range(100):
            d = ui.get(url, "data")
            if d["stats"]["records"] == 66:
                break
            time.sleep(0.1)
        assert d["stats"]["records"] == 66
        print("Quota after", [w["minutes"] for w in d["quotas"][0]["windows"]])
        print("Open dialog:", page.locator("dialog .pager").inner_text())
        with page.expect_download() as dl:
            page.locator("[data-act=exportDetail]").click()
        dest = tmp / "out.csv"
        dl.value.save_as(dest)
        with dest.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.reader(f))[1:]
        assert len(rows) == 65
        print("CSV actual counts:", len(rows), "unique:", len(set(x[16] for x in rows)))
        for j in [2, 3]:
            page.locator(f'[data-act=dialogPage][data-value="{j}"]').click()
            expect(page.locator("dialog .pager span")).to_have_text(f"{j} / 3")
            batch.extend(cells.all_inner_texts())
        assert len(batch) == len(set(batch)) == 65 and set(batch) == set(
            x[16] for x in rows
        )
        expect(page.locator("#snapshotNote")).to_be_visible()
        page.locator("[data-act=freshDetail]").click()
        expect(page.locator("dialog .pager")).to_contain_text("66")
        assert cells.first.inner_text() == "175"
        print("65 rows on three pages and CSV, refreshed to 66 unique calls")
        page.locator("[data-act=close]").click()
        page.locator('a.navitem[href="#quota"]').click()
        page.wait_for_selector(".qmetrics")
        expect(page.locator("[data-act=window]")).to_have_count(2)
        print("Quota UI buttons:", page.locator("[data-act=window]").all_inner_texts())
        b.close()
    finally:
        ui.stop(p, url)
