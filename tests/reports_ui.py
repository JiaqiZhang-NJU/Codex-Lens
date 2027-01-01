"""Headless EXE regressions for attribution, budgets, calendar summaries and anonymous downloads."""

from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from random import Random
import tempfile
import time

from playwright.sync_api import expect, sync_playwright
import ui
import task_ui

MARKERS = (
    "sample-only-secret",
    "private-title",
    "example-only",
    "Atlas Studio",
    "hidden-model",
    "file://",
    "C:/demo",
    "no-known-price",
)


def annual(home):
    """A deterministic, local-time fixture covering a complete past calendar year."""
    folder = home / "sessions"
    folder.mkdir(parents=True)
    year = ui.NOW.year - 1
    start = datetime(year, 1, 1)
    rng = Random(127)
    streams = []
    for j in range(5):
        sid = "sample-only-secret-" + str(j)
        streams.append(
            ui.record(
                start,
                "session_meta",
                dict(
                    id=sid,
                    auth_mode="chatgpt",
                    model_provider="openai",
                    account_id="example-only",
                    cwd="C:/demo/" + sid,
                ),
            )
        )
    models = [
        "gpt-6.3-astra",
        "gpt-6.2-sol",
        "gpt-6.1-terra",
        "gpt-6.2-astra",
        "hidden-model",
    ]
    calls = total = active = 0
    for i in range((datetime(year + 1, 1, 1) - start).days):
        d = start + timedelta(days=i)
        if i and rng.random() < (0.37 if d.weekday() > 4 else 0.135):
            continue
        active += 1
        for j in range(1 + rng.randrange(4)):
            index = rng.choices(range(5), [45, 22, 16, 11, 6])[0]
            model = rng.choices(models, [42, 30, 16, 9, 3])[0]
            hour = rng.choices(
                [9, 10, 11, 13, 14, 15, 16, 18, 19, 20, 21, 22],
                [1, 2, 2, 1, 2, 3, 2, 1, 3, 4, 3, 2],
            )[0]
            dt = d.replace(hour=hour, minute=rng.randrange(15))
            streams[index] += ui.record(
                dt,
                "turn_context",
                dict(turn_id=f"sample-only-secret-{i}-{j}", model=model, effort="high"),
            )
            for k in range(2 + rng.randrange(14)):
                incoming = rng.randrange(10000, 65000)
                out = rng.randrange(250, 2800)
                cached = int(incoming * rng.uniform(0.55, 0.97))
                total += incoming + out
                calls += 1
                streams[index] += ui.record(
                    dt + timedelta(minutes=k * 3),
                    "event_msg",
                    dict(
                        type="token_count",
                        info=dict(
                            last_token_usage=ui.tokens(incoming, cached, out, out // 2)
                        ),
                    ),
                )
    for i, data in enumerate(streams):
        (folder / f"rollout-anon-{i}.jsonl").write_bytes(data)
    return year, calls, total, active


def responsive(page):
    for theme in ("dark", "light"):
        page.evaluate("theme=>document.documentElement.dataset.theme=theme", theme)
        for width in (320, 390, 768, 1440):
            page.set_viewport_size(dict(width=width, height=1000))
            spill = page.evaluate(
                """()=>[...document.querySelectorAll('html,body,dialog[open],.dlgBody,.recapChart,.recapTools,.recapMain,.recapRanks,.limitItem,.sourceAudit')].filter(e=>e.scrollWidth>e.clientWidth+2).map(e=>[e.className||e.tagName,e.clientWidth,e.scrollWidth])"""
            )
            assert not spill, (width, theme, spill)


def tasks(page, url, folder):
    home = folder / "fixture"
    page.goto(url + "#tasks")
    name = page.locator(".taskName").first
    expect(name).not_to_contain_text("private-title")
    page.locator("[data-act=titleTasks]").click()
    expect(name).to_contain_text("private-title")
    expect(page.locator(".taskIntro")).to_contain_text("人工指定 0 次")

    def click(a):
        page.locator(
            f'dialog[open] [data-act="{a}"],body:not(:has(dialog[open])) main [data-act="{a}"]'
        ).first.click()

    def closed():
        page.wait_for_selector("dialog", state="hidden")

    def bill():
        name.click()
        expect(page.locator(".bill")).to_be_visible()

    bill()
    expect(page.locator(".sourceAudit")).to_contain_text("预计可少用")
    expect(page.locator(".sourceAudit")).to_contain_text("时间推断 9 次")
    page.locator(".sourceAudit summary").click()
    expect(page.locator(".unitPrices tbody tr")).to_have_count(2)
    responsive(page)
    click("attribution")
    expect(page.locator(".sourceTurns tbody tr").first).to_contain_text("按时间推断")
    page.locator("#filterSource").fill("推断")
    expect(page.locator(".sourceTurns tbody tr")).to_have_count(1)
    click("reassign")
    page.locator("#findTask").fill("private-title")
    assert page.locator("#destination option").count() > 3
    page.locator("#destination").select_option("own")
    responsive(page)
    click("confirmAssign")
    closed()
    expect(page.locator(".taskIntro")).to_contain_text("人工指定 9 次")
    isolated = (
        page.locator("tr").filter(has_text="已人工指定").locator(".taskName").first
    )
    isolated.click()
    click("attribution")
    click("reassign")
    expect(page.locator("#destination")).to_have_value("own")
    page.locator("#destination").select_option("")
    click("confirmAssign")
    closed()
    expect(page.locator(".taskIntro")).to_contain_text("人工指定 0 次")
    bill()
    click("taskBudget")
    page.locator("#maxTokens").fill("500")
    page.locator("#maxCost").fill("0.001")
    click("setLimit")
    closed()
    page.goto(url + "#projects")
    click("projectBudget")
    page.locator("#maxTokens").fill("100")
    click("setLimit")
    closed()
    page.goto(url + "#costs")
    expect(page.locator(".limitItem")).to_have_count(2)
    expect(page.locator(".limitItem").filter(has_text="已达预算").first).to_be_visible()
    expect(page.locator(".missingRates")).to_contain_text("no-known-price")
    responsive(page)
    click("fillPrice")
    expect(page.locator("[data-sel=calendarModel]")).to_have_value("no-known-price")
    for i, v in enumerate(["2", "1", "5"]):
        page.locator(f'[data-rate="{i}"]').fill(v)
    click("saveDate")
    closed()
    expect(page.locator(".missingRates")).to_have_count(0)
    expect(page.locator("#page")).to_contain_text("按调用计价 100.0%")
    click("taskBudget")
    click("deleteLimit")
    closed()
    expect(page.locator(".limitItem")).to_have_count(1)
    page.goto(url + "#settings")
    click("privateMode")
    page.wait_for_selector("[data-act=privateMode].chosen")
    page.goto(url + "#tasks")
    expect(name).not_to_contain_text("private-title")
    assert "private-title" not in page.locator("#page").inner_text()
    page.goto(url + "#costs")
    expect(page.locator(".limitItem")).to_have_count(1)
    assert "Atlas Studio" not in page.locator("#page").inner_text()
    assert home.is_dir()


def download(page, ext, folder, stem):
    with page.expect_download() as dl:
        page.locator(f'[data-act=digestSave][data-value="{ext}"]').click()
    assert dl.value.suggested_filename.startswith("Codex-Lens-")
    path = folder / (stem + "." + ext)
    dl.value.save_as(path)
    raw = path.read_bytes()
    for marker in MARKERS:
        assert (
            marker.encode() not in raw
            and marker.encode("utf-16-be").hex().upper().encode() not in raw
        ), marker
    if ext == "pdf":
        assert raw.startswith(b"%PDF-1.4") and raw.endswith(b"%%EOF\n")
        assert len(raw) > 50000 and b"/ToUnicode" in raw
        assert raw[int(raw.split(b"startxref\n")[-1].splitlines()[0]) :].startswith(
            b"xref"
        )
    else:
        doc = raw.decode()
        assert "匿名导出" in doc and "<script" not in doc and "https://" not in doc
    return path


def recaps(page, url, folder, expected=None):
    page.goto(url + "#digest")
    page.wait_for_selector(".recapMain")

    def period(k):
        page.locator(f'[data-act=digestPeriod][data-value="{k}"]').click()
        page.wait_for_selector(f'[data-act=digestPeriod][data-value="{k}"].on')

    def move(k):
        page.locator(f'[data-act=digestMove][data-value="{k}"]').click()

    if ui.LIVE:
        # Reconcile using a single isolated DB snapshot, with no export or screenshot.
        import sqlite3

        db = sqlite3.connect(
            (folder / "data" / "usage.db").as_uri() + "?mode=ro", uri=True
        )
        try:
            sample = db.execute("SELECT min(t) FROM calls WHERE hidden=0").fetchone()[0]
            assert sample
            dt = datetime.fromtimestamp(sample / 1000)
            a, b = datetime(dt.year, 1, 1), datetime(dt.year + 1, 1, 1)
            counts = db.execute(
                "SELECT count(*),sum(i+o) FROM calls WHERE hidden=0 AND t>=? AND t<?",
                (int(a.timestamp() * 1000), int(b.timestamp() * 1000)),
            ).fetchone()
        finally:
            db.close()
        page.locator("#digestDate").fill(dt.date().isoformat())
        period("year")
        expect(page.locator(".recapStats")).to_contain_text(f"{counts[1]:,}")
        expect(page.locator(".recapStats")).to_contain_text(f"{counts[0]:,} 次调用")
        responsive(page)
        print(
            "Live annual summary reconciled in an isolated data directory. No reports exported."
        )
        return
    year, calls, total, active = expected
    expect(page.locator("[data-act=digestSave][data-value=pdf]")).to_be_disabled()
    expect(page.locator("[data-act=digestRecent]")).to_have_count(4)
    last_year = page.locator("[data-act=digestRecent][data-value=year]")
    assert f"{total:,}" in last_year.get_attribute("title")
    last_year.click()
    expect(page.locator(".recapMain")).to_contain_text(f"{year} 年度")
    expect(page.locator(".recapStats")).to_contain_text(f"{total:,}")
    expect(page.locator(".recapStats")).to_contain_text(f"{calls:,} 次调用")
    expect(page.locator(".recapStats")).to_contain_text(f"{active} 天")
    expect(page.locator(".digestModels")).to_contain_text("其他模型")
    assert page.locator(".heatCell").count() in (365, 366)
    responsive(page)
    page.mouse.move(0, 0)
    page.evaluate("document.activeElement.blur(); window.scrollTo(0,0)")
    page.wait_for_selector("#toast.visible", state="hidden")
    ui.save(page, "19")
    out = ui.IMAGES or folder
    html = download(page, "html", out, "annual")
    pdf = download(page, "pdf", out, "annual")
    assert f"{total:,}" in html.read_text(encoding="utf8")
    assert f"{total:,}".encode("utf-16-be").hex().upper().encode() in pdf.read_bytes()
    preview = page.context.browser.new_page()
    requests = []
    preview.on("request", lambda req: requests.append(req.url))
    preview.goto(html.as_uri())
    expect(preview.locator("svg")).to_contain_text(f"{total:,}")
    assert len(requests) == 1, "External resource in standalone report"
    preview.close()
    page.locator(".heatCell").first.click()
    expect(page.locator(".recapChart")).to_contain_text(f"{year}-01-01 活跃时段")
    page.locator(".hourBin").first.click()
    expect(page.locator("#hourReadout")).to_contain_text("00:00")
    page.locator('[data-act=digestPick][data-value=""]').click()
    page.locator("#digestDate").fill(f"{year}-01-01")
    for k, title in (("week", "周报"), ("day", "日报"), ("month", "月报")):
        period(k)
        expect(page.locator(".recapMain")).to_contain_text(title)
        expect(page.locator(".hourBin")).to_have_count(24)
        responsive(page)
        download(page, "html", folder, k)
        download(page, "pdf", folder, k)
    move(1)
    expect(page.locator(".recapMain")).to_contain_text(f"{year}-02")
    move(0)
    expect(page.locator("#digestDate")).to_have_value(ui.NOW.date().isoformat())
    page.goto(url + "#settings")
    page.locator("[data-act=privateMode]").click()
    page.wait_for_selector("[data-act=privateMode].chosen")
    page.goto(url + "#digest")
    period("year")
    move(-1)
    expect(page.locator(".recapMain")).to_contain_text(f"{year} 年度")
    assert html.read_bytes() == download(page, "html", folder, "private").read_bytes()
    download(page, "pdf", folder, "private")
    print(
        "Calendar periods, trends, anonymous HTML/PDF downloads and privacy checked",
        calls,
        total,
        active,
    )


def run(browser, folder, mode):
    home = folder / "fixture"
    expected = None
    if mode == "tasks":
        task_ui.fixture(home)
        (home / "session_index.jsonl").write_text(
            json.dumps({"id": "root", "thread_name": "private-title"}) + "\n",
            encoding="utf8",
        )
    elif mode == "report":
        expected = annual(home)
    proc, url = ui.start(folder, None if ui.LIVE else home)
    page = browser.new_page(
        viewport=dict(width=1440, height=1000), locale="zh-CN", accept_downloads=True
    )
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.set_default_timeout(20000)
    try:
        deadline = time.monotonic() + 150
        while not ui.get(url, "pulse")["rev"]:
            assert time.monotonic() < deadline, "scan timeout"
            time.sleep(0.1)
        if mode == "tasks":
            tasks(page, url, folder)
            print(
                "Title opt-in, correction and undo, sensitivity, limits, and price backfill checked"
            )
        else:
            recaps(page, url, folder, expected)
        assert not errors, errors
    except Exception:
        if not ui.LIVE:
            print(
                errors[:3],
                page.locator("#toast").inner_text()
                if page.locator("#toast").count()
                else "",
            )
            ui.save(page, "fail19-" + mode)
        raise
    finally:
        page.close()
        ui.stop(proc, url)


if __name__ == "__main__":
    with sync_playwright() as pw:
        opts = (
            {"executable_path": os.environ["LENS_BROWSER"]}
            if os.environ.get("LENS_BROWSER")
            else {"channel": "msedge"}
        )
        browser = pw.chromium.launch(headless=True, **opts)
        try:
            for mode in ["live"] if ui.LIVE else ["report", "tasks"]:
                with tempfile.TemporaryDirectory() as d:
                    run(browser, Path(d), mode)
        finally:
            browser.close()
