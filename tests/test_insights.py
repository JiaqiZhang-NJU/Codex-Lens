"""Reconcile corrected tasks, anonymous reports, clock boundaries and opt-in limits."""

from datetime import date, datetime, timedelta
import csv
import io
import json
import unittest

import alerts
import digest
import metrics
import policy
import reports
import spending
from storage import stamp
from tasks import key, source_key, UNKNOWN
import test_tasks as fx

A = key("alpha", "a")
B = key("alpha", "b")
SRC = source_key("sub", "inner")
NO_TURN = source_key("alpha", "")
NOW = stamp(fx.START + timedelta(minutes=5))


class Insights(unittest.TestCase):
    setUp = fx.TaskTests.setUp
    add = fx.TaskTests.add
    report = fx.TaskTests.report
    check = fx.TaskTests.check

    def get(self, route, **options):
        q = reports.Report(
            self.folder,
            self.cfg,
            {"alpha": "PrivateTitle"},
            dict(route=route, **options),
        )
        try:
            return q.query()
        finally:
            q.close()

    def recap(self, period="day", anchor=None, now=NOW, **options):
        return self.get(
            "digest",
            period=period,
            anchor=anchor or datetime.fromtimestamp(now / 1000).date().isoformat(),
            now=now,
            **options,
        )

    def test_correct_and_restore(self):
        before = self.check()
        q = self.report(task=A).detail()
        self.assertEqual(q["bill"]["confidence"], "review")
        self.assertEqual(q["sources"][0]["key"], SRC)
        self.assertEqual(q["bill"]["inferredN"], 4)
        self.cfg["assignments"] = {SRC: B, NO_TURN: B}
        after = self.check()
        self.assertEqual(before["summary"], after["summary"])
        self.assertEqual(after["unassigned"]["n"], 0)
        self.assertEqual(self.report(task=A).detail()["bill"]["n"], 66)
        q = self.report(task=B)
        d = q.detail()
        self.assertEqual(d["bill"]["n"], 9)
        self.assertEqual(d["bill"]["manualN"], 6)
        self.assertEqual(d["bill"]["confidence"], "manual")
        self.assertEqual(sum(s["n"] for s in d["sources"]), 9)
        fp = io.StringIO()
        q.csv(fp)
        self.assertEqual(len(list(csv.reader(io.StringIO(fp.getvalue())))), 10)
        self.assertEqual(self.recap()["manual"], 6)
        self.assertEqual(self.recap()["inferred"], 0)
        self.assertEqual(self.recap()["assigned"], before["summary"]["total"])
        self.cfg["assignments"] = {}
        self.assertEqual(self.check()["assigned"], before["assigned"])

    def test_detach_and_unassigned(self):
        self.cfg["assignments"] = {SRC: "own", NO_TURN: "own"}
        self.assertEqual(len(self.get("destinations")["choices"]), 7)
        self.assertEqual(self.report(task=SRC).detail()["bill"]["n"], 4)
        self.assertEqual(self.report(task=NO_TURN).detail()["bill"]["n"], 2)
        self.cfg["assignments"] = {SRC: UNKNOWN}
        self.assertEqual(self.check(filters={"kind": "agent"})["unassigned"]["n"], 4)
        self.assertEqual(self.report(task=UNKNOWN).detail()["bill"]["n"], 6)

    def test_titles_opt_in_and_hidden(self):
        self.assertNotIn("PrivateTitle", self.get("tasks")["list"][0]["name"])
        self.cfg["titleTasks"] = True
        self.assertIn("PrivateTitle", self.get("tasks")["list"][0]["name"])
        self.cfg["taskNotes"] = {
            A: {"name": "manual-name", "tags": ["private-tag"], "into": ""}
        }
        self.assertEqual(self.get("tasks")["list"][0]["name"], "manual-name")
        self.cfg["hideNames"] = True
        self.assertNotRegex(
            json.dumps(self.get("destinations")), "PrivateTitle|manual-name|private-tag"
        )

    def test_trend_and_peers(self):
        self.assertNotIn("savings", self.report(task=A).detail()["peers"])
        self.add("later", [("large", 200, 90), ("large", 4600, 1)])
        self.idx.scan()
        data = self.report(task=key("later", "large")).detail()
        self.assertGreaterEqual(data["peers"]["n"], 3)
        lo, hi = data["peers"]["savings"]
        self.assertGreater(hi, 0)
        self.assertGreaterEqual(hi, lo)
        self.assertLess(max(x["slot"] for x in data["trend"]), 16)
        for k in ("total", "n", "cost", "missing"):
            self.assertAlmostEqual(sum(x[k] for x in data["trend"]), data["bill"][k])

    def test_recent_reports_are_closed_not_rolling(self):
        today = datetime.fromtimestamp(NOW / 1000).date()
        a = digest.recent(self.idx.db, today)
        self.assertEqual(len(a), 4)
        self.assertEqual(sum(x["n"] for x in a), 0)
        next_day = digest.recent(self.idx.db, today + timedelta(days=1))
        self.assertEqual(next_day[0]["n"], 82)
        self.assertEqual(next_day[0]["total"], self.check()["summary"]["total"])
        jan = digest.recent(self.idx.db, date(2027, 1, 1))
        self.assertEqual([x["n"] for x in jan], [0, 0, 0, 82])
        self.assertEqual(jan[-1]["anchor"], "2026-12-31")
        self.assertEqual(jan[-1]["active"], 1)

    def test_calendar_and_privacy(self):
        self.cfg.update(
            titleTasks=True,
            taskNotes={A: dict(name="alias-secret", tags=["leak"], into="")},
        )
        base = self.check()
        for p in ("day", "week", "month", "year"):
            r = self.recap(p, filters={"project": "not-a-project"})
            self.assertEqual(r["summary"]["total"], base["summary"]["total"])
            self.assertEqual(sum(r["hours"]), base["summary"]["total"])
            self.assertEqual(sum(d["n"] for d in r["days"]), 82)
            self.assertEqual(sum(m["total"] for m in r["models"]), sum(r["hours"]))
            self.assertEqual(r["projectRanks"][0]["total"], sum(r["hours"]))
            self.assertEqual(r["taskCount"], 5)
            self.assertEqual(r["streak"], 1)
            self.assertEqual(r["active"], 1)
            self.assertEqual(r["models"][0]["model"], "其他模型")
            self.assertNotRegex(
                json.dumps(r),
                "PrivateTitle|alias-secret|leak|alpha|Trial|trial|demo|gpt-fast|" + A,
            )
        self.assertEqual(self.recap("week")["days"][0]["weekday"], 0)
        self.assertEqual(len(self.recap("year")["days"]), 365)
        self.assertEqual(self.recap("day", "2025-01-02")["summary"]["n"], 0)

    def test_streak_future_and_leap(self):
        self.add("dates", [("x", i * 86400, 1) for i in (1, 2, 4, 5, 6)])
        self.idx.scan()
        self.assertEqual(self.recap("month")["summary"]["n"], 82)
        r = self.recap("month", now=NOW + 5 * 86400000)
        self.assertEqual((r["active"], r["best"], r["streak"]), (5, 3, 2))
        self.assertEqual(sum(x["n"] for x in r["days"] if x["future"]), 0)
        self.assertEqual(r["summary"]["n"], 86)
        self.assertEqual(len(self.recap("month", "2024-02-29")["days"]), 29)
        self.assertEqual(len(self.recap("year", "2024-02-29")["days"]), 366)
        self.assertEqual(
            digest.bounds("2025-01-01", "week"), (date(2024, 12, 30), date(2025, 1, 6))
        )
        for anchor, p in [
            ("2024-02-30", "day"),
            ("1999-12-01", "year"),
            ("2026-06-02", "other"),
            ("2027-01-01", "day"),
        ]:
            with self.assertRaises(ValueError):
                self.recap(p, anchor)

    def test_missing_rates(self):
        self.cfg["rates"].pop("gpt-fast")
        r = self.get("costs", now=NOW)
        self.assertEqual(r["unpriced"][0]["key"], "gpt-fast")
        self.assertEqual(r["unpriced"][0]["n"], 4)
        self.assertEqual(self.recap()["summary"]["missing"], 4)
        self.cfg["priceHistory"] = {"gpt-fast": {"2026-06-01": [2.0, 1.0, 2.0]}}
        self.assertFalse(self.get("costs", now=NOW)["unpriced"])
        self.assertEqual(self.recap()["summary"]["missing"], 0)

    def test_scoped_alerts(self):
        task = self.check()["list"][0]
        project = task["project"]
        self.cfg.update(
            alerts=True,
            quiet=["00:00", "00:00"],
            spending=policy.spending(
                {
                    "task": {A: {"tokens": task["total"], "usd": 0.000001}},
                    "project": {project: {"tokens": 1}},
                }
            ),
        )
        rows = spending.read(self.folder, self.cfg, {}, {}, NOW)
        by_kind = {r["kind"]: r for r in rows}
        self.assertEqual(by_kind["task"]["exceeded"], ["tokens", "usd"])
        self.assertEqual(by_kind["project"]["tokens"], self.check()["summary"]["total"])
        monitor = alerts.Alerts(self.folder)
        self.assertFalse(monitor.check([], dict(self.cfg, alerts=False), NOW, rows))
        self.assertFalse(
            monitor.check([], dict(self.cfg, quiet=["00:00", "23:59"]), NOW, rows)
        )
        msg = monitor.check([], self.cfg, NOW, rows)
        self.assertIn("项目本月", msg)
        self.assertIn("任务累计", msg)
        self.assertNotIn(project, msg)
        self.assertNotIn(project, monitor.path.read_text())
        self.assertFalse(alerts.Alerts(self.folder).check([], self.cfg, NOW, rows))
        self.cfg["spending"]["task"][A]["tokens"] = 100
        rows = spending.read(self.folder, self.cfg, {}, {}, NOW)
        self.assertIn("任务累计", monitor.check([], self.cfg, NOW, rows))
        self.assertFalse(monitor.check([], self.cfg, NOW, rows))
        after = spending.read(
            self.folder, self.cfg, {}, {}, stamp(datetime(2026, 7, 1))
        )
        self.assertEqual(
            {r["kind"]: r["tokens"] for r in after},
            {"task": task["total"], "project": 0},
        )

    def test_settings_limits_reject_invalid_and_round_trip(self):
        data = {
            "assignments": {SRC: B},
            "titleTasks": True,
            "spending": {"task": {A: {"usd": 2}}},
        }
        config = metrics.settings(data)
        for k in data:
            self.assertEqual(
                config[k], metrics.settings(json.loads(json.dumps(config)))[k]
            )
        for bad in (
            {"assignments": {"invalid": "own"}},
            {"assignments": {A: "not-an-id"}},
            {"spending": {"other": {}}},
            {"spending": {"task": {"invalid": {"usd": 1}}}},
            *[
                {"spending": {"project": {"p": v}}}
                for v in (
                    {"usd": float("nan")},
                    {"tokens": 0},
                    {"tokens": True},
                    {"tokens": -1},
                    {"usd": 1e10},
                )
            ],
        ):
            with self.assertRaises(ValueError):
                metrics.settings(bad)
