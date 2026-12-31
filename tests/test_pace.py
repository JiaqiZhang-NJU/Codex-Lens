from datetime import datetime
from pathlib import Path
import tempfile
import unittest

import alerts
import metrics
from pace import HOUR as H, analyze, period_rate


class PaceTests(unittest.TestCase):
    start = round(datetime(2026, 2, 10, 12).timestamp() * 1000)

    def test_coverage_history_and_interval(self):
        s = [[self.start + i * H // 6, 2 + i / 3] for i in range(6 * 36 + 1)]
        w = analyze(s, 10080, self.start + 168 * H)
        self.assertEqual(w["recent"], [2.0, 2.0, 2.0])
        self.assertEqual(w["active"], 36)
        self.assertEqual(w["habit"], 2.0)
        self.assertEqual(w["days"], 1)
        self.assertLess(w["bounds"][0], w["end"])
        self.assertLess(w["end"], w["bounds"][1])
        self.assertIsNone(period_rate([[0, 10], [4 * H, 20]], 1))
        self.assertIsNone(period_rate([[0, 10], [4 * H, 20]], 24))

    def test_rollover_and_partial_day(self):
        m = self.start + 12 * H
        s = [[m - H, 2], [m - 100, 4], [m + H, 8]]
        w = analyze(s, 10080, m + 4 * H)
        self.assertEqual(w["today"]["spent"], 4)
        self.assertFalse(w["today"]["partial"])
        self.assertTrue(analyze(s[-1:], 10080, m + 4 * H)["today"]["partial"])

    def test_account_plan_reset_and_topup(self):
        r = self.start + 60 * H

        def rec(i, u, p="p", a="a", reset=r):
            return [self.start + i * H, p, [[10080, reset, u]], a]

        base = [rec(0, 5), rec(1, 8), rec(2, 14)]

        def current(*extra):
            return metrics.forecast(base + list(extra), [])["windows"][0]

        self.assertIsNotNone(current()["slope"])
        for row in [
            rec(3, 22, "other"),
            rec(3, 30, a="b"),
            rec(3, 2),
            rec(3, 1, reset=r + H),
        ]:
            self.assertIsNone(current(row)["end"])
        self.assertIsNone(current(rec(3, 9, reset=self.start))["end"])
        self.assertEqual(current(rec(3, 30, reset=r + 1000))["count"], 4)

    def test_partial_snapshot_uses_separate_timestamps(self):
        t = self.start
        rows = [
            (t, "pro", [[300, t + 4 * H, 55], [10080, t + 100 * H, 95]], "a"),
            (t + 2 * H, "pro", [[300, t + 4 * H, 65]], "a"),
        ]
        q = metrics.forecast(rows, [])
        short, week = q["windows"]
        self.assertEqual([short["time"], week["time"]], [t + 2 * H, t])
        self.assertFalse(alerts.messages(q, week, metrics.settings({}), t + 2 * H))
        after = (t + 3 * H, "plus", [[300, t + 4 * H, 32]], "a")
        self.assertEqual(len(metrics.forecast(rows + [after], [])["windows"]), 1)
        another = (t + 3 * H, "pro", [[300, t + 4 * H, 32]], "b")
        self.assertEqual(len(metrics.forecast(rows + [another], [])["windows"]), 1)

    def test_bad_settings(self):
        for item in [
            {"thresholds": ["5"]},
            {"thresholds": [0]},
            {"budgets": {"fake": 2}},
            {"budgets": {"anonymous/10080": -2}},
            {"quiet": ["00:00", "25:00"]},
            {"quiet": None},
            {"burst": True},
        ]:
            with self.assertRaises(ValueError):
                metrics.settings(item)


class Notifications(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)
        self.t = int(datetime(2026, 1, 2, 12, 0).timestamp() * 1000)
        self.cfg = metrics.settings({})
        self.w = dict(reset=self.t + 4 * H, minutes=300, used=72, end=None, lastHour=4)
        self.q = dict(time=self.t, plan="pro", account="a", windows=[self.w])
        self.alert = alerts.Alerts(self.path)

    def check(self):
        return self.alert.check([self.q], self.cfg, self.t)

    def test_quiet_hours(self):
        for a, b, test in [
            (23, 8, True),
            (21, 5, True),
            (6, 19, False),
            (23, 23, False),
        ]:
            self.assertEqual(
                alerts.quiet([f"{a:02d}:00", f"{b:02d}:00"], self.t - 11 * H), test
            )
        self.cfg["quiet"] = ["11:00", "13:00"]
        self.assertFalse(self.check())
        self.cfg["quiet"] = ["13:00", "14:00"]
        self.assertIn("30%", self.check())

    def test_restart_multiple_thresholds_reset_and_accounts(self):
        self.assertIn("30%", self.check())
        self.alert = alerts.Alerts(self.path)
        self.assertFalse(self.check())
        self.w["used"] = 98
        self.assertIn("5%", self.check())
        self.w["reset"] += 2000
        self.assertFalse(self.check())
        self.w["used"] = 87
        self.assertFalse(self.check())
        self.w["reset"] += 3 * H
        self.assertIn("20%", self.check())
        self.q["account"] = "b"
        self.assertIn("20%", self.check())

    def test_expired_stale_surge_and_early(self):
        self.w.update(used=16, end=self.t + H, lastHour=12)
        msg = self.check()
        self.assertIn("耗尽", msg)
        self.assertIn("近一小时", msg)
        self.assertFalse(self.check())
        self.w["used"] = 96
        self.q["time"] = self.t - 2 * H
        self.assertFalse(self.check())
        self.q["time"] = self.t
        self.w["reset"] = self.t - 1
        self.assertFalse(self.check())
