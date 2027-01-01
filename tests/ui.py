"""End-to-end Windows checks against an isolated executable and disposable fixtures.
Usage: python tests/ui.py path/to/CodexLens.exe [preview-directory] [--live]
Requires Playwright + Chromium or Edge. --live only reads metadata in default Codex logs.
"""

import csv
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import urllib.parse
from playwright.sync_api import sync_playwright, expect

EXE = Path(sys.argv[1]).resolve()
IMAGES = (
    Path(sys.argv[2]).resolve()
    if len(sys.argv) > 2 and not sys.argv[2].startswith("-")
    else None
)
if IMAGES:
    IMAGES.mkdir(parents=True, exist_ok=True)
LIVE = "--live" in sys.argv
if not EXE.is_file():
    raise ValueError("Missing executable")
NOW = datetime.now().astimezone()


def stamp(dt):
    return (
        dt.astimezone(timezone.utc)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def record(dt, k, p):
    return (
        json.dumps(dict(timestamp=stamp(dt), type=k, payload=p), ensure_ascii=False)
        + "\n"
    ).encode()


def tokens(i, c, o, q):
    return dict(
        input_tokens=i,
        cached_input_tokens=c,
        output_tokens=o,
        reasoning_output_tokens=q,
        total_tokens=i + o,
    )


def item(t, last, cum, pct=28):
    # Simulated independent 5-hour and weekly reset windows.
    age = (NOW - t).total_seconds()
    week = int((age + 3 * 86400 - 0.01) // (7 * 86400))
    hours = int((age + 2 * 3600 - 0.01) // 18000)
    used = round((7 * 86400 - age - 3 * 86400 + week * 7 * 86400) / (7 * 86400) * 84, 1)
    if not week and pct != 28:
        used = max(0, pct)
    lim = dict(
        limit_id="codex",
        primary=dict(
            window_minutes=10080,
            used_percent=used,
            resets_at=int(NOW.timestamp()) + 86400 * (3 - week * 7),
        ),
        secondary=dict(
            window_minutes=300,
            used_percent=round((3 * 3600 - age + hours * 18000) / 18000 * 70, 1),
            resets_at=int(NOW.timestamp()) + (2 - hours * 5) * 3600,
        ),
        plan_type="pro",
    )
    return record(
        t,
        "event_msg",
        dict(
            type="token_count",
            info=dict(last_token_usage=last, total_token_usage=cum),
            rate_limits=lim,
        ),
    )


def fixture(root):
    active = root / "sessions" / "demo"
    active.mkdir(parents=True)
    names = [
        "图形学实验",
        "浮光笔记",
        "Atlas Studio",
        "机器学习导论",
        "API 网关",
        "个人主页",
        "可视化实验室",
        "数据结构",
        "图像检索",
        "索引优化",
        "Atlas CLI",
        "图像标注",
        "问题记录",
        "演示文稿",
        "图书管理",
        "后端实验",
        "数据处理",
        "批量测试",
        "表格检查",
        "新项目",
        "安全测试 <script>not_a_tag()</script>",
    ]
    history = root / "session_index.jsonl"
    rng = random.Random(42)
    size = [
        0.42,
        0.62,
        0.44,
        0.28,
        0.79,
        0.65,
        0.93,
        0.48,
        0.3,
        0.63,
        0.53,
        0.92,
        0.67,
        0.9,
    ]
    paths = []
    expected = 0
    for j, name in enumerate(names):
        path = active / f"rollout-{j}.jsonl"
        sid = "demo-" + str(j)
        parent = (
            dict(parent_thread_id="demo-0", source={"subagent": {"thread_spawn": {}}})
            if j == 1
            else {}
        )
        with path.open("wb") as f:
            f.write(
                record(
                    NOW - timedelta(days=15),
                    "session_meta",
                    dict(
                        id=sid,
                        model_provider="openai",
                        creator_account_id="demo-account",
                        cwd="C:/demo/" + name,
                        **parent,
                    ),
                )
            )
            s = [0, 0, 0, 0]
            for d, m in enumerate(size):
                dt = (NOW - timedelta(days=13 - d)).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                slots = max(1, int((60 if j < 3 else 30 if j < 6 else 5) * m))
                for k in range(slots):
                    t = dt + (min(dt + timedelta(hours=23), NOW) - dt) * (k + 1) / slots
                    model = rng.choices(
                        ["gpt-6.3-astra", "gpt-6.2-sol", "gpt-6.1-terra", "gpt-6-luna"],
                        [54, 26, 13, 7],
                    )[0]
                    f.write(
                        record(
                            t,
                            "turn_context",
                            dict(
                                model=model,
                                effort=["low", "medium", "high"][j % 3],
                                turn_id=f"demo-turn-{j}-{d}-{k}",
                            ),
                        )
                    )
                    i = rng.randint(4000, 40000)
                    c = int(i * rng.uniform(0.42, 0.88))
                    o = int(i * rng.uniform(0.04, 0.24))
                    expected += i + o
                    q = int(o * rng.uniform(0.2, 0.8))
                    s = [x + y for x, y in zip(s, [i, c, o, q])]
                    hours = (t - (NOW - timedelta(days=4))).total_seconds() / 3600
                    day, hour = divmod(hours, 24)
                    pc = round(
                        12 * day
                        + 0.08 * hour
                        + min(6, max(0, hour - 6)) * 0.9
                        + min(4, max(0, hour - 17)) * 1.17,
                        1,
                    )
                    f.write(item(t, tokens(i, c, o, q), tokens(*s), max(0, pc)))
        paths.append(path)
        with history.open("ab") as f:
            f.write(
                (
                    json.dumps(dict(id=sid, thread_name=name + " · 实验记录")) + "\n"
                ).encode()
            )
    return paths[0], expected


def start(tmp, root):
    ready = tmp / ("out" + str(time.time_ns()) + ".json")
    args = [
        *(
            [os.environ.get("LENS_PYTHON", sys.executable)]
            if EXE.suffix == ".py"
            else []
        ),
        str(EXE),
        "--no-open",
        "--data",
        str(tmp / "data"),
        "--ready",
        str(ready),
        "--idle",
        "120",
    ]
    if root:
        args += ["--home", str(root)]
    p = subprocess.Popen(
        args,
        cwd=tmp,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    for _ in range(400):
        if ready.exists():
            return p, json.loads(ready.read_text())["url"]
        if p.poll() is not None:
            raise RuntimeError("process stopped " + str(p.returncode))
        time.sleep(0.05)
    raise TimeoutError("Unable to start")


def get(url, route):
    with urllib.request.urlopen(url + route, timeout=15) as r:
        body = r.read()
        if r.headers.get("Content-Encoding") == "gzip":
            import gzip

            body = gzip.decompress(body)
        return json.loads(body)


def post(url, route):
    req = urllib.request.Request(
        url + route,
        data=b"{}",
        headers={"Origin": url.rstrip("/").rsplit("/", 1)[0], "X-Lens": "1"},
    )
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.status


def stop(p, url):
    if p.poll() is None:
        try:
            post(url, "exit")
        except OSError:
            pass
        p.wait(timeout=15)


def save(page, name):
    if IMAGES:
        page.screenshot(path=IMAGES / (name + ".png"))


def check_layout(page, w):
    report = page.evaluate("""() => {
     let bad=[];
     if(document.documentElement.scrollWidth>innerWidth+1)bad.push('page too wide');
     const els=[...document.querySelectorAll('.bar small:not([hidden])')].map(e=>e.getBoundingClientRect());
     for(let i=1;i<els.length;i++)if(els[i].left<els[i-1].right-1)bad.push('labels collide');
     for(const e of document.querySelectorAll('.big,.kicker,.chartfoot b,.btn:not(.chip),.segment,.kpi,.head,.statline,.charts,.share,.filterline'))if(e.scrollWidth>e.clientWidth+2)bad.push(e.className+'/'+e.scrollWidth+'>'+e.clientWidth);
     return bad;
    }""")
    assert not report, (w, report)


def test(browser, tmp, root):
    p, url = start(tmp, root)
    page = browser.new_page(
        viewport={"width": 1440, "height": 1000}, locale="zh-CN", accept_downloads=True
    )
    errors = []
    external = []
    other = []
    origins = {urllib.parse.urlsplit(url).netloc}
    page.on(
        "pageerror",
        lambda e: (errors.append(str(e)), print("UI error", str(e)[:200], flush=True)),
    )
    page.on(
        "console",
        lambda m: (
            print("UI failure", m.text[:150], flush=True) if m.type == "error" else None
        ),
    )

    def audit_request(r):
        u = urllib.parse.urlsplit(r.url)
        if u.scheme not in ("http", "https"):
            return
        if u.netloc not in origins:
            external.append(u.netloc)
        elif not r.url.startswith(url):
            other.append((r.method, u.path.split("/")[-1]))

    page.on("request", audit_request)
    page.set_default_timeout(9000)

    def click(a, sel=""):
        page.locator(f'[data-act="{a}"]' + sel).first.click()
        page.wait_for_timeout(75)

    def route(k):
        if not page.locator("#nav").is_visible():
            click("menu")
        page.locator('#side a.navitem[href="#' + k + '"]').click()
        page.wait_for_url("**/#" + k)
        page.wait_for_timeout(100)

    try:
        page.goto(url)
        if not LIVE:
            page.wait_for_selector(".empty")
            path, expected = fixture(root)
            click("refresh")
        page.wait_for_selector(".kpi", timeout=60000)
        data = get(url, "data")
        assert "sessions" not in data
        assert data["stats"]["bad"] == 0 and not data["stats"]["errors"], data["stats"]
        print(
            "Indexed",
            data["stats"]["files"],
            "files,",
            data["stats"]["records"],
            "calls",
            flush=True,
        )
        if LIVE:
            route("settings")
            click("privacy")
            page.wait_for_selector("[data-act=privacy].chosen")
            route("overview")
        page.mouse.move(0, 0)
        page.wait_for_timeout(2750)
        save(page, "overview")
        print("Overview", page.locator(".kpi .big").all_inner_texts(), flush=True)
        for w in [
            1920,
            1536,
            1440,
            1366,
            1280,
            1161,
            1160,
            1100,
            1031,
            1024,
            900,
            881,
            880,
            768,
            641,
            640,
            480,
            421,
            420,
            390,
            360,
            320,
        ]:
            page.set_viewport_size({"width": w, "height": 900})
            page.wait_for_timeout(60)
            check_layout(page, w)
            if w in [390, 1280]:
                save(page, "overview-" + str(w))
        page.set_viewport_size({"width": 1440, "height": 1000})
        click("theme")
        page.wait_for_selector("html[data-theme=dark]")
        page.mouse.move(0, 0)
        page.wait_for_timeout(2750)
        save(page, "dark")
        click("theme")
        page.wait_for_selector("html[data-theme=light]")
        click("period", "[data-value=today]")
        expect(page.locator(".bar")).to_have_count(24)
        check_layout(page, 1440)
        page.locator(".bar").nth(5).hover()
        assert page.locator("#tip").is_visible()
        for metric in ("hit", "cost", "count", "output", "token"):
            page.locator("[data-sel=metric]").select_option(metric)
            assert page.locator("[data-sel=metric]").input_value() == metric
        click("legend", '[data-value="1"]')
        assert page.locator(".legend .off").count() == 1
        click("range")
        page.keyboard.press("Escape")
        page.wait_for_selector("dialog", state="hidden")
        click("range")
        click("period", "[data-value=all]")
        click("unit", "[data-value=month]")
        check_layout(page, 1440)
        click("unit", "[data-value=day]")
        page.locator(".bar").last.click()
        page.wait_for_selector("dialog table.details")
        if not LIVE:
            assert page.locator("dialog tbody tr").count() == 30
            if page.locator(
                'dialog [data-act=dialogPage][data-value="2"]:enabled'
            ).count():
                click("dialogPage", '[data-value="2"]')
                page.wait_for_selector("dialog tbody tr")
                with page.expect_download() as download:
                    click("exportDetail")
                item_file = tmp / "hour.csv"
                download.value.save_as(item_file)
                with item_file.open(encoding="utf-8-sig", newline="") as f:
                    assert len(list(csv.reader(f))) > 31
        click("one")
        assert page.locator("dialog dd").count() >= 15
        click("back")
        click("close")
        click("range")
        page.locator("#from").fill(NOW.date().isoformat())
        page.locator("#until").fill(NOW.date().isoformat())
        click("dates")
        expect(page.locator(".bar")).to_have_count(24)
        click("range")
        click("period", '[data-value="14"]')
        click("filter")
        page.locator("dialog [data-sel=kind]").select_option("main")
        click("apply")
        page.wait_for_selector(".chip")
        click("clear", "[data-value=all]")
        route("reports")
        page.wait_for_selector("table.details tbody tr")
        assert page.locator("table.details tbody tr").count() == 14
        with page.expect_download() as download:
            click("exportReport")
        report = tmp / "summary.csv"
        download.value.save_as(report)
        with report.open(encoding="utf-8-sig", newline="") as f:
            report_data = list(csv.reader(f))
        assert len(report_data) == 15
        totals = sum(int(r[1]) for r in report_data[1:])
        if not LIVE:
            assert totals == expected
        click("unit", "[data-value=hour]")
        click("unit", "[data-value=month]")
        click("unit", "[data-value=day]")
        route("projects")
        page.wait_for_selector(".record")
        page.locator("#search").fill("not-present-99999")
        page.wait_for_selector("#results .empty")
        page.locator("#search").fill("")
        page.wait_for_selector("#results .record")
        if page.locator('[data-act=page][data-value="2"]:enabled').count():
            click("page", '[data-value="2"]')
            click("page", '[data-value="1"]')
        page.locator(".record").first.click()
        page.wait_for_url("**/#sessions")
        page.wait_for_selector("[data-act=sessionMode]")
        page.locator(".record").first.click()
        page.wait_for_selector("dialog tr td")
        click("close")
        click("clear", "[data-value=all]")
        click("sessionMode", "[data-value=id]")
        page.locator("[data-sel=sort]").select_option("q")
        route("models")
        for key in ["effort", "tier", "provider", "billing", "account", "model"]:
            click("groupBy", f"[data-value={key}]")
            assert page.locator(".record").count()
        route("quality")
        page.wait_for_selector("text=日志完整性")
        assert page.locator("text=未计价模型").first.is_visible()
        if not LIVE:
            save(page, "quality")
        route("quota")
        if not LIVE:
            page.locator("[data-sel=quotaAccount]").select_option(index=1)
            page.wait_for_selector(".qmetrics")
            assert page.locator(".qmetrics").count() == 1
            page.locator("[data-sel=quotaAccount]").select_option(index=0)
            page.mouse.move(0, 0)
            page.wait_for_selector("#toast.visible", state="hidden")
            save(page, "quota")
            click("theme")
            page.wait_for_selector("html[data-theme=dark]")
            page.mouse.move(0, 0)
            page.wait_for_timeout(2750)
            save(page, "quota-dark")
            click("theme")
            page.wait_for_selector("html[data-theme=light]")
            click("window", '[data-value="300"]')
            assert page.locator(".cycles tbody tr").count() > 0
            click("window", '[data-value="10080"]')
            click("budget")
            page.locator("[data-limit$='/10080']").fill("6.17")
            page.locator("#thresholds").fill("105")
            click("saveBudget")
            assert page.locator("dialog").is_visible()
            page.locator("#thresholds").fill("35，12,5")
            page.locator("#quiet0").fill("21:00")
            click("saveBudget")
            page.wait_for_selector("dialog", state="hidden")
            expect(page.locator(".qmetrics")).to_contain_text("6.17%")
            print(
                "Quota windows, history, budget, thresholds and quiet period checked",
                flush=True,
            )
        assert page.locator(".qmetrics").count() >= 1
        page.locator("details:has(.samples) > summary").first.click()
        expect(page.locator(".samples").first).to_be_visible()
        page.set_viewport_size({"width": 390, "height": 844})
        check_layout(page, 390)
        page.set_viewport_size({"width": 1440, "height": 1000})
        route("costs")
        page.wait_for_selector(".insights .rankLine")
        page.locator(".insights .rankLine [data-act=detail]").first.click()
        page.wait_for_selector("dialog table.details")
        click("close")
        click("pricing")
        page.locator("#monthly").fill("28")
        page.locator('[data-model="gpt-6.3-astra"] input').first.fill("5.55")
        page.locator("#speed").check()
        click("savePrice")
        page.wait_for_selector("dialog", state="hidden")
        # The saved settings close the dialog before the new SQL report arrives.
        expect(page.locator(".valueBox")).to_contain_text("28.00")
        route("overview")
        if not LIVE:
            with page.expect_download() as download:
                click("export")
            file = tmp / "output.csv"
            download.value.save_as(file)
            with file.open(encoding="utf-8-sig", newline="") as f:
                rows = list(csv.reader(f))
            assert len(rows) == data["stats"]["records"] + 1
            assert sum(int(x[16]) for x in rows[1:]) == expected
            print("CSV checked", len(rows) - 1, flush=True)
            prior = page.locator(".kpi .big").first.inner_text()
            line = item(
                datetime.now().astimezone(),
                tokens(200, 40, 50, 20),
                tokens(200, 40, 50, 20),
            )
            with path.open("ab") as f:
                f.write(line[:50])
            post(url, "scan")
            page.wait_for_timeout(900)
            assert page.locator(".kpi .big").first.inner_text() == prior
            with path.open("ab") as f:
                f.write(line[50:])
            expect(page.locator(".kpi .big").first).not_to_have_text(
                prior, timeout=13000
            )
            assert (
                int(page.locator(".kpi .big").first.inner_text().replace(",", ""))
                == int(prior.replace(",", "")) + 250
            )
            print("Live append +250 verified", flush=True)
        route("settings")
        if not LIVE:
            assert page.locator("[data-act=startup]").is_disabled()
            page.wait_for_timeout(2800)
            page.mouse.move(0, 0)
            click("privacy")
            page.wait_for_selector("[data-act=privacy].chosen")
            assert str(tmp).lower() not in page.locator("main").inner_text().lower()
            page.wait_for_timeout(2850)
            page.evaluate("window.scrollTo(0,0)")
            page.wait_for_timeout(150)
            save(page, "desktop")
            page.set_viewport_size({"width": 320, "height": 800})
            check_layout(page, 320)
            page.set_viewport_size({"width": 1440, "height": 1000})
            click("privacy")
            page.wait_for_selector("[data-act=privacy].chosen", state="detached")
            click("background")
            page.wait_for_selector("[data-act=background].chosen")
            click("background")
            page.wait_for_selector("[data-act=background].chosen", state="detached")
            click("backup")
            page.wait_for_selector("text=备份完成")
            click("close")
            click("privacy")
            page.wait_for_selector("[data-act=privacy].chosen")
            click("backups")
            click("chooseBackup")
            with page.expect_navigation(wait_until="domcontentloaded"):
                click("restore")
            # Restoring an older backup cannot lower the current privacy level.
            page.wait_for_selector("[data-act=privacy].chosen", timeout=15000)
            assert get(url, "pulse")["settings"]["hideNames"] is True
            assert str(tmp).lower() not in page.locator("main").inner_text().lower()
            click("privacy")
            page.wait_for_selector("[data-act=privacy]:not(.chosen)", timeout=15000)
            assert len(get(url, "backups")) == 2
            click("clearCache")
            click("clearStorage")
            page.wait_for_selector("dialog", state="hidden", timeout=20000)
            assert get(url, "data")["stats"]["records"] == data["stats"]["records"] + 1
            assert get(url, "view")["sorts"]["sessions"] == "q"
            print("Backup, restoration, cache and saved view checked", flush=True)
        with page.expect_response(
            lambda r: r.url == url + "rebuild", timeout=180000
        ) as response:
            click("rebuild")
        result = response.value
        assert result.ok and result.json().get("safety"), result.status
        click("exit")
        click("stop")
        p.wait(timeout=20)
        page.wait_for_timeout(2750)
        p, url = start(tmp, root)
        origins.add(urllib.parse.urlsplit(url).netloc)
        page.goto(url)
        page.wait_for_selector(".kpi", timeout=30000)
        settings = get(url, "pulse")["settings"]
        assert (
            settings["monthly"] == 28 and settings["rates"]["gpt-6.3-astra"][0] == 5.55
        )
        assert settings["speed"] is True
        if not LIVE:
            route("sessions")
            page.wait_for_selector("[data-sel=sort]")
            assert page.locator("[data-sel=sort]").input_value() == "q"
            route("overview")
        if not LIVE:
            assert (
                settings["thresholds"] == [35, 12, 5]
                and settings["quiet"][0] == "21:00"
            )
            assert list(settings["budgets"].values()) == [6.17]
        p2, url2 = start(tmp, root)
        assert url2 == url
        p2.wait(timeout=15)
        for req in [
            urllib.request.Request(url + "exit", data=b"{}"),
            urllib.request.Request(url + "pulse", headers={"Host": "other.invalid"}),
        ]:
            try:
                urllib.request.urlopen(req, timeout=4)
            except urllib.error.HTTPError as e:
                assert e.code == 403
            else:
                raise AssertionError("bad origin did not fail")
        print("Restart, settings, reuse, request checks passed", flush=True)
        assert not errors, errors
        if other:
            print("Other paths on the two local test listeners", other, flush=True)
        assert not external, external
        if not LIVE:
            # Emulate touch with an independent viewport and no mouse hover.
            mobile = browser.new_page(
                viewport={"width": 375, "height": 812},
                has_touch=True,
                is_mobile=True,
                locale="zh-CN",
            )
            try:
                mobile.goto(url)
                mobile.wait_for_selector(".kpi")
                mobile.locator("#menu").tap()
                mobile.locator('a.navitem[href="#reports"]').tap()
                mobile.wait_for_selector("table.details")
                mobile.locator("table.details button").first.tap()
                mobile.wait_for_selector("dialog table.details")
                mobile.locator("[data-act=close]").tap()
                mobile.locator("[data-act=range]").tap()
                mobile.locator("dialog [data-act=period][data-value=today]").tap()
                check_layout(mobile, 375)
            finally:
                mobile.close()
    finally:
        page.close()
        stop(p, url)


if __name__ == "__main__":
    with sync_playwright() as pw, tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        opts = {}
        if os.environ.get("LENS_BROWSER"):
            opts["executable_path"] = os.environ["LENS_BROWSER"]
        elif os.name == "nt":
            opts["channel"] = "msedge"
        b = pw.chromium.launch(headless=True, **opts)
        try:
            test(b, tmp, None if LIVE else tmp / "codex 测试")
        finally:
            b.close()
    print("UI passed")
