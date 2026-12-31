"""Regression suite for the per-call index, page API and local recovery."""

import csv
import io
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import desktop
import maintenance
import metrics
import preferences
import reports
import storage
import transfer


def line(t, k, **data):
    return (
        json.dumps({"type": k, "payload": data, "timestamp": t.isoformat()}) + "\n"
    ).encode()


def item(t, i=100, o=10, c=50, w=5):
    return line(
        t,
        "event_msg",
        type="token_count",
        info=dict(
            last_token_usage=dict(
                input_tokens=i,
                cached_input_tokens=c,
                cache_write_input_tokens=w,
                output_tokens=o,
                reasoning_output_tokens=2,
            )
        ),
    )


class Database(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(lambda: self.idx.close() if hasattr(self, "idx") else None)
        self.root = Path(self.tmp.name)
        self.home = self.root / "codex"
        folder = self.home / "sessions"
        folder.mkdir(parents=True)
        self.log = folder / "demo.jsonl"
        self.first = datetime(2026, 1, 5, 1, 5, tzinfo=timezone.utc)
        self.cfg = metrics.settings(
            {"rates": {"gpt-test": [2, 1, 5], "deepseek-test": [2, 1, 5]}}
        )
        t = self.first
        self.meta = line(
            t,
            "session_meta",
            id="test",
            model_provider="openai",
            cwd="C:/Demo",
            auth_mode="chatgpt",
            account_id="private",
        ) + line(t, "turn_context", model="gpt-test", effort="high", turn_id="=formula")
        self.log.write_bytes(
            self.meta + b"".join(item(t + timedelta(seconds=i)) for i in range(65))
        )
        self.idx = storage.Index([self.home], self.root)
        self.idx.scan()

    def report(self, **params):
        q = reports.Report(
            self.root, self.cfg, self.idx.titles, {"route": "reports", **params}
        )
        self.addCleanup(q.close)
        return q

    def test_migration_and_incremental_aggregation(self):
        self.assertFalse(self.idx.scan())
        self.assertNotIn("calls", self.idx.files[self.log])
        indexes = {r[1] for r in self.idx.db.execute("PRAGMA index_list(calls)")}
        self.assertTrue(
            {
                "calls_time",
                "calls_model",
                "calls_project",
                "calls_account",
                "calls_thread",
            }
            <= indexes
        )
        self.assertEqual(
            self.idx.db.execute("SELECT sum(n) FROM hourly").fetchone()[0], 65
        )
        with self.log.open("ab") as f:
            f.write(item(self.first + timedelta(hours=4)))
        self.idx.scan()
        self.assertEqual(
            self.idx.db.execute("SELECT sum(n) FROM hourly").fetchone()[0], 66
        )
        self.assertEqual(
            self.idx.db.execute("SELECT count(*) FROM calls").fetchone()[0], 66
        )
        self.idx.close()
        with sqlite3.connect(self.root / "usage.db") as db:
            db.execute("PRAGMA user_version=0")
            db.execute("CREATE TABLE files(id TEXT PRIMARY KEY,v INTEGER,payload BLOB)")
        db.close()
        self.idx = storage.Index([self.home], self.root)
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 66)
        self.assertEqual(
            self.idx.db.execute("PRAGMA user_version").fetchone()[0], storage.SCHEMA
        )
        self.assertFalse(
            self.idx.db.execute(
                "SELECT name FROM sqlite_master WHERE name='files'"
            ).fetchall()
        )

    def test_all_pages_total_and_export(self):
        count = 0
        items = []
        for page, size in [(1, 30), (2, 30), (3, 5)]:
            data = self.report(page=page).detail()
            self.assertEqual(len(data["items"]), size)
            count += size
            items.extend(row[1][0] for row in data["items"])
            self.assertEqual(data["total"]["total"], 7150)
        self.assertEqual(len(set(items)), count)
        self.assertEqual(items, sorted(items, reverse=True))
        out = io.StringIO()
        self.assertEqual(self.report().csv(out), 65)
        rows = list(csv.reader(io.StringIO(out.getvalue())))[1:]
        self.assertEqual(sum(int(r[16]) for r in rows), 7150)
        self.assertEqual(rows[0][4], "'=formula")
        self.assertNotIn("private", out.getvalue())
        self.assertAlmostEqual(
            sum(float(r[17]) for r in rows), self.report().query()["summary"]["cost"]
        )
        self.cfg["hideNames"] = True
        out = io.StringIO()
        self.report().csv(out)
        self.assertNotIn("C:/Demo", out.getvalue())
        self.assertNotIn("账号", out.getvalue().splitlines()[-1])

    def test_mixed_billing_and_long_input(self):
        t = self.first
        self.log.write_bytes(
            self.meta
            + line(
                t,
                "event_msg",
                type="thread_settings_applied",
                thread_settings=dict(service_tier="priority"),
            )
            + item(t, 300000)
            + line(t, "turn_context", model="deepseek-test", model_provider="other")
            + item(t)
            + line(t, "turn_context", model="unknown")
            + item(t)
        )
        self.idx.scan()
        self.cfg.update(speed=True, write12=True)
        data = self.report().query()["summary"]
        normal = 2 * (100 - 50 - 5 + 2.5 * 5) + 50 + 5 * 10
        long = 2 * (2 * (2 * (300000 - 50 - 5 + 2.5 * 5) + 50) + 5 * 10 * 1.5)
        self.assertAlmostEqual(data["cost"], (normal * 2 + long) / 1e6)
        self.assertEqual(data["missing"], 1)
        self.assertEqual(data["unknown"], 110)
        self.assertEqual(
            self.report(filters={"model": "unknown"}).query()["summary"]["total"], 110
        )
        self.assertEqual(
            self.report(filters={"billing": "plan"}).query()["summary"]["total"], 300010
        )
        self.assertEqual(
            self.report(filters={"provider": "other"}).query()["summary"]["n"], 2
        )

    def test_filter_search_and_parameter_validation(self):
        data = self.report(route="projects", search="Demo").query()
        self.assertEqual(data["found"], 1)
        self.assertEqual(
            self.report(route="projects", search="not-a-project").query()["found"], 0
        )
        self.assertEqual(
            self.report(filters={"project": "c:/demo"}).query()["summary"]["n"], 65
        )
        self.assertEqual(
            self.report(filters={"model": "' OR 1=1 --"}).query()["summary"]["n"], 0
        )
        for bad in [
            dict(sort="total;"),
            dict(key="*"),
            dict(page=0),
            dict(filters={"t": "123"}),
            dict(unit="bad"),
        ]:
            with self.assertRaises(ValueError):
                self.report(**bad)

    def test_restore_retains_absent_files_and_tamper_check(self):
        prefs = preferences.validate({"preset": "7", "sorts": {"sessions": "n"}})
        saved = maintenance.backup(self.idx, self.cfg, prefs)
        moved = self.root / "offline.txt"
        self.log.rename(moved)
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 0)
        self.cfg["monthly"] = 33
        cfg, view, safety = maintenance.restore(self.idx, saved, self.cfg, prefs)
        self.assertNotEqual(saved, safety)
        self.assertEqual(cfg["monthly"], 0)
        self.assertEqual(view["sorts"]["sessions"], "n")
        self.idx.close()
        self.idx = storage.Index([self.home], self.root)
        self.idx.scan()
        self.assertEqual(self.idx.stats()["retained"], 1)
        self.assertEqual(self.idx.stats()["records"], 65)
        (self.root / "backups" / saved / "settings.json").write_text("{}")
        for invalid in [saved, "../offline.txt", "", None]:
            with self.assertRaises(ValueError):
                maintenance.files(self.root, invalid)
        self.idx.clear()
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 0)
        self.assertTrue(moved.exists())

    def test_open_snapshot_survives_inserts_and_expires(self):
        from types import SimpleNamespace
        from snapshots import Snapshots, Expired

        m = SimpleNamespace(folder=self.root, settings=self.cfg, titles={}, paths={})
        pool = Snapshots(limit=2, ttl=60)
        self.addCleanup(pool.sweep, True)
        with pool.reader(m, "detail", {}) as r:
            first = r.detail()
        token = first["snapshot"]
        with self.log.open("ab") as f:
            f.write(item(self.first + timedelta(hours=1)))
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 66)
        seen = first["items"]
        for n in (2, 3):
            with pool.reader(m, "detail", {"snapshot": token, "page": n}) as r:
                seen += r.detail()["items"]
        self.assertEqual(len(seen), 65)
        self.assertEqual(len({x[1][0] for x in seen}), 65)
        with pool.reader(m, "csv", {"snapshot": token}) as r:
            self.assertEqual(r.csv(io.StringIO()), 65)
        with (
            patch("snapshots.monotonic", return_value=1e15),
            self.assertRaises(Expired),
        ):
            with pool.reader(m, "detail", {"snapshot": token}):
                pass
        self.assertFalse(pool.open)

    def test_unmounted_source_survives_scan_and_restart(self):
        temp = self.root / "disconnected"
        self.home.rename(temp)
        self.assertTrue(self.idx.scan())
        self.assertEqual(self.idx.stats()["records"], 65)
        self.assertEqual(self.idx.stats()["offline"], 1)
        self.idx.close()
        self.idx = storage.Index([self.home], self.root)
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 65)
        temp.rename(self.home)
        self.assertTrue(self.idx.scan())
        self.assertEqual(self.idx.stats()["offline"], 0)
        self.assertEqual(self.idx.stats()["records"], 65)

    def test_calendar_boundary(self):
        t = datetime(2026, 12, 31, 23, 59, 59).astimezone()
        self.log.write_bytes(self.meta + item(t) + item(t + timedelta(seconds=1)))
        self.idx.scan()
        point = int((t + timedelta(seconds=1)).timestamp() * 1000)
        for unit in ["hour", "day", "month"]:
            result = self.report(unit=unit, now=point).query()
            self.assertEqual([b["total"] for b in result["bins"]], [110, 110])
        self.assertEqual(
            self.report(route="overview", now=point).query()["cards"]["month"]["x"][
                "n"
            ],
            1,
        )


class Desktop(unittest.TestCase):
    def test_preferences_and_delta(self):
        prefs = preferences.validate(
            dict(
                unit="month",
                preset="custom",
                custom=["2026-01-01", "2026-04-01"],
                filters={"kind": "main"},
            )
        )
        self.assertEqual(prefs["unit"], "month")
        for obj in [
            dict(preset="custom"),
            dict(filters={"x": 3}),
            dict(sorts={"sessions": "x"}),
            dict(custom=["not-a-date", "42"]),
        ]:
            with self.assertRaises(ValueError):
                preferences.validate(obj)
        pages = transfer.Pages()
        first = pages.response({"a": [1, 2], "x": 3}, client="first")
        for i in range(30):
            pages.response({"other": i})
        next_ = pages.response({"a": [1, 2, 3], "x": 4}, first["token"], "first")
        self.assertEqual(next_["delta"], [(("a",), [3], "append"), (("x",), 4)])
        self.assertIn("full", pages.response({}, first["token"], "other"))

    def test_windows_startup_opt_in(self):
        registry = MagicMock()
        values = {}

        def read(key, name):
            if name not in values:
                raise FileNotFoundError()
            return values[name], 1

        registry.QueryValueEx.side_effect = read
        registry.SetValueEx.side_effect = lambda key, name, x, k, v: values.update(
            {name: v}
        )
        registry.DeleteValue.side_effect = lambda key, name: values.pop(name)
        self.assertFalse(desktop.startup(None, registry))
        self.assertTrue(desktop.startup(True, registry))
        self.assertTrue(values["CodexLens"].endswith('" --background'))
        self.assertFalse(desktop.startup(False, registry))
        self.assertFalse(values)
        self.assertIn(
            "75.0%",
            desktop.tooltip(
                [dict(time=100, windows=[dict(reset=1000, minutes=300, used=25)])], 200
            ),
        )

    def test_manual_check_sends_no_usage(self):
        with patch("urllib.request.build_opener") as factory:
            send = factory.return_value.open
            send.return_value.__enter__.return_value.read.return_value = (
                b'{"version":"1.4.0"}'
            )
            self.assertTrue(maintenance.check_version()["available"])
            req = send.call_args.args[0]
            self.assertEqual(
                req.full_url, "https://jqzhang.top/codex-lens/version.json"
            )
            self.assertIsNone(req.data)
            self.assertEqual(req.get_method(), "GET")
