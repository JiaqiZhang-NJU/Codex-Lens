"""Each counted call must have exactly one home, including missing turns."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
import csv
import io
import tempfile
import unittest

import metrics
import reports
import storage
from tasks import UNKNOWN, key
from test_database import item, line

START = datetime(2026, 6, 2, 10, tzinfo=timezone.utc)


class TaskTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.home = self.folder / "example"
        self.logs = self.home / "sessions"
        self.logs.mkdir(parents=True)
        self.cfg = metrics.settings(
            {"rates": {"gpt-demo": [2, 1, 5], "gpt-fast": [1, 0.5, 2]}}
        )
        self.idx = storage.Index([self.home], self.folder)
        self.addCleanup(self.idx.close)
        self.add(
            "alpha",
            [("a", 0, 65), ("b", 70, 3), ("c", 75, 3), ("d", 81, 3), ("", 90, 2)],
        )
        self.add("sub", [("inner", 10, 4)], "alpha", model="gpt-fast")
        self.add("sub2", [("a", 100, 1)], "alpha")
        self.add("detached", [("a", 0, 1)])
        self.idx.scan()

    def add(self, sid, turns, parent="", model="gpt-demo", kind="agent"):
        path = self.logs / (sid + ".jsonl")
        data = line(
            START,
            "session_meta",
            id=sid,
            model_provider="openai",
            cwd="C:/Trial",
            auth_mode="chatgpt",
            account_id="demo",
            parent_thread_id=parent,
            source={"subagent": {"other": "guardian"}} if kind == "review" else "cli",
        )
        for turn, start, n in turns:
            t = START + timedelta(seconds=start)
            data += line(t, "turn_context", model=model, effort="high", turn_id=turn)
            for j in range(n):
                data += item(
                    t + timedelta(seconds=j), i=100 + (7 if parent else 0), c=40
                )
        path.write_bytes(data)
        return path

    def report(self, **params):
        q = reports.Report(self.folder, self.cfg, {}, dict(route="tasks", **params))
        self.addCleanup(q.close)
        return q

    def check(self, **params):
        x = self.report(**params).query()
        for field in "i c w o q total n missing unknown cost".split():
            self.assertAlmostEqual(
                x["summary"][field], x["assigned"][field] + x["unassigned"][field]
            )
        return x

    def test_reconciliation_and_containment(self):
        x = self.check()
        self.assertEqual(x["found"], 5)
        self.assertEqual(x["assigned"]["n"], 80)
        self.assertEqual(x["unassigned"]["n"], 2)
        self.assertEqual(x["list"][0]["k"], key("alpha", "a"))
        q = self.report(task=key("alpha", "a"))
        first = q.detail()
        self.assertEqual(first["bill"]["n"], 70)
        self.assertEqual(first["bill"]["inferred"], 4 * 117)
        self.assertEqual(first["bill"]["agents"], 5 * 117)
        self.assertEqual(len(first["edges"]), 3)
        self.assertEqual(
            sum(x["total"] for x in first["roles"]), first["bill"]["total"]
        )
        self.assertEqual(sum(x["n"] for x in first["modelCosts"]), 70)
        self.assertEqual(self.report(task=UNKNOWN).detail()["bill"]["n"], 2)
        for filters in (
            {"kind": "agent"},
            {"model": "gpt-fast"},
            {"effort": "high"},
            {"model": "none"},
            {"account": "anonymous"},
        ):
            self.check(filters=filters)
        only = self.check(filters={"kind": "agent"})
        self.assertEqual(only["found"], 1)
        self.assertEqual(only["list"][0]["k"], key("alpha", "a"))
        self.assertEqual(only["list"][0]["n"], 5)
        self.assertEqual(self.check(search="gpt-fast")["found"], 1)

    def test_task_read_transaction(self):
        k = key("alpha", "a")
        q = self.report(task=k)
        data = q.detail()
        self.add(
            "alpha",
            [("a", 0, 66), ("b", 70, 3), ("c", 75, 3), ("d", 81, 3), ("", 90, 2)],
        )
        self.idx.scan()
        items = data["items"]
        for page in [2, 3]:
            q.page = page
            items += q.detail()["items"]
        self.assertEqual(len(items), 70)
        self.assertEqual(len({(r["id"], r["t"]) for r in items}), 70)
        self.assertEqual(sum(r["total"] for r in items), data["bill"]["total"])
        self.assertEqual(self.report(task=k).detail()["bill"]["n"], 71)

    def test_ambiguity_nested_and_unmatched(self):
        self.add("ambiguous", [("a1", 1, 12), ("a2", 4, 8)])
        self.add("ambChild", [("other", 7, 2)], "ambiguous")
        self.add("nested", [("inner", 12.5, 1)], "sub", kind="review")
        self.add("orphan", [("other", 7, 1)], "none")
        self.add("noTurn", [("", 23, 1)], "alpha")
        self.idx.scan()
        self.assertEqual(
            self.report(task=key("ambChild", "other")).detail()["bill"]["n"], 2
        )
        self.assertEqual(
            self.report(task=key("orphan", "other")).detail()["bill"]["n"], 1
        )
        x = self.check()
        self.assertEqual(x["unassigned"]["n"], 3)
        self.assertEqual(x["assigned"]["approval"], 117)

    def test_metadata_merge_tags_and_search(self):
        a, b = key("alpha", "a"), key("alpha", "b")
        cfg = {
            "taskNotes": {
                a: dict(name="Notebook <x>", tags=["test", "demo", "demo"]),
                b: dict(into=a),
            }
        }
        self.cfg = metrics.settings({**self.cfg, **cfg})
        x = self.check(search="noteBook")
        self.assertEqual(x["found"], 1)
        self.assertEqual(x["list"][0]["n"], 73)
        self.assertEqual(x["list"][0]["members"], 2)
        self.assertEqual(x["list"][0]["tags"], ["test", "demo"])
        self.assertEqual(self.check(search="demo")["found"], 4)
        self.assertEqual(self.report(task=a).detail()["bill"]["n"], 73)
        self.cfg["hideNames"] = True
        self.assertEqual(self.check(search="notebook")["found"], 0)
        self.assertFalse(self.report(task=a).detail()["bill"]["tags"])
        self.cfg = metrics.settings({})
        self.assertEqual(self.check()["found"], 5)

    def test_invalid_names_cycles_and_task_key(self):
        a, b, c = (key("alpha", k) for k in "abc")
        for data in [
            {UNKNOWN: {}},
            {a: dict(name="line\nbreak")},
            {a: dict(tags=["a"] * 9)},
            {a: dict(into=a)},
            {a: dict(into=b), b: dict(into=c)},
            {a: dict(into=b), b: dict(into=a)},
        ]:
            with self.assertRaises(ValueError):
                metrics.settings({"taskNotes": data})
        with self.assertRaises(ValueError):
            self.report(task="bad").detail()

    def test_peer_budgets_use_prior_tasks_only(self):
        self.add(
            "late",
            [
                ("before1", 140, 4),
                ("before2", 150, 5),
                ("focus", 165, 8),
                ("future", 200, 100),
            ],
        )
        self.idx.scan()
        k = key("late", "focus")
        p = self.report(task=k).detail()["peers"]
        self.assertEqual(p["n"], 7)
        self.assertEqual(p["tokens"], 330)
        self.assertGreaterEqual(p["buffer"], p["tokens"])
        self.assertGreater(p["cost"], 0)
        self.assertIsNone(self.report(task=UNKNOWN).detail()["peers"])
        ids = [key("late", t) for t in ("before1", "before2", "focus")] + [
            key("alpha", "b")
        ]
        self.cfg = metrics.settings(
            {**self.cfg, "taskNotes": {x: dict(tags=["trial"]) for x in ids}}
        )
        p = self.report(task=k).detail()["peers"]
        self.assertEqual((p["n"], p["basis"], p["tokens"]), (3, "标签", 440))

    def test_anomalies_and_missing_price(self):
        path = self.add("growth", [("test", 120, 0)], model="unpriced-model")
        with path.open("ab") as f:
            f.write(item(START + timedelta(seconds=120), i=8000, c=7400))
            f.write(item(START + timedelta(seconds=121), i=18000, c=2500))
        self.idx.scan()
        data = self.report(task=key("growth", "test")).detail()
        self.assertEqual(data["counts"], dict(context=1, cache=1))
        self.assertEqual(data["bill"]["missing"], 2)
        self.assertIsNone(data["items"][1]["cost"])
        self.check()

    def test_observed_quota_is_scoped(self):
        self.add("work", [("focus", 150, 5)])
        self.idx.scan()
        db = self.idx.db
        account = db.execute("SELECT account FROM calls WHERE sid='work'").fetchone()[0]
        start = round(START.timestamp() * 1000)
        import json

        def observe(sec, u, reset=3000):
            payload = json.dumps([[10080, start + reset * 1000, u]])
            with db:
                db.execute(
                    "INSERT INTO samples VALUES(?,?,?,?,?,?,?,0)",
                    (1, "work", start + sec * 1000, "demo", payload, str(sec), account),
                )

        observe(149, 10)
        observe(154, 14)
        k = key("work", "focus")
        info = self.report(task=k).detail()["accounts"][0]
        self.assertEqual(info["change"], 4)
        self.assertEqual(info["other"], 0)
        self.assertIsNotNone(info["estimate"])
        self.add("parallel", [("focus", 152, 1)])
        self.idx.scan()
        info = self.report(task=k).detail()["accounts"][0]
        self.assertGreater(info["other"], 0)
        self.assertIsNone(info["estimate"])
        observe(153, 11, 7000)
        self.assertFalse(self.report(task=k).detail()["accounts"])

    def test_merged_date_prices_match_export_after_append(self):
        k = key("alpha", "a")
        self.cfg = metrics.settings(
            {
                **self.cfg,
                "priceHistory": {"gpt-demo": {"2026-06-03": [4, 1.5, 9]}},
                "taskNotes": {key("later", "extra"): dict(into=k)},
                "speed": True,
                "write12": True,
            }
        )
        p = self.add("later", [("extra", 86400, 3)])
        self.idx.scan()
        q = self.report(task=k)
        x = q.detail()["bill"]
        self.assertEqual(x["n"], 73)
        self.assertAlmostEqual(self.check()["list"][0]["cost"], x["cost"])
        with p.open("ab") as f:
            f.write(item(START + timedelta(seconds=86500)))
        self.idx.scan()
        file = io.StringIO()
        self.assertEqual(q.csv(file), 73)
        rows = list(csv.reader(io.StringIO(file.getvalue())))[1:]
        self.assertEqual(sum(int(r[16]) for r in rows), x["total"])
        self.assertAlmostEqual(sum(float(r[17]) for r in rows), x["cost"], places=6)
        self.assertNotEqual(rows[0][17], rows[-1][17])
        self.assertEqual(self.report(task=k).detail()["bill"]["n"], 74)

    def test_private_csv_and_unassigned_export(self):
        self.cfg["anonymousExport"] = True
        q = self.report(task=UNKNOWN)
        file = io.StringIO()
        self.assertEqual(q.csv(file), 2)
        rows = list(csv.reader(io.StringIO(file.getvalue())))[1:]
        for r in rows:
            for col in [1, 2, 3, 4, 6, 8, 9, 19]:
                self.assertFalse(r[col])
        self.assertNotIn("alpha", file.getvalue())
        self.assertNotIn("gpt-demo", file.getvalue())

    def test_child_overlap_partial_time_filter(self):
        a = round((START + timedelta(seconds=10)).timestamp() * 1000)
        b = a + 4000
        r = self.report(task=key("alpha", "a"), a=a, b=b).detail()
        self.assertEqual(r["bill"]["n"], 8)
        self.assertEqual(r["bill"]["agents"], 4 * 117)
        self.assertEqual(r["bill"]["inferred"], 4 * 117)
        self.assertEqual(len(r["items"]), 8)

    def test_legacy_ledger_restore_and_repair(self):
        import ledger
        import maintenance
        import preferences
        import sqlite3
        from contextlib import closing

        k = key("alpha", "a")
        self.cfg = metrics.settings(
            {**self.cfg, "taskNotes": {k: dict(name="Recorded", tags=["tested"])}}
        )
        saved = maintenance.backup(self.idx, self.cfg, preferences.validate({}))
        with closing(
            sqlite3.connect(self.folder / "backups" / saved / "usage.db")
        ) as db:
            maintenance.validate_db(db)
            self.assertFalse(
                db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='task_hours'"
                ).fetchone()
            )
        with self.idx.db:
            self.idx.db.execute("DELETE FROM task_hours")
        self.assertFalse(ledger.health(self.idx)["ok"])
        self.idx.clear()
        self.idx.scan()
        self.assertTrue(ledger.health(self.idx)["ok"])
        self.cfg, _, _ = maintenance.restore(
            self.idx, saved, self.cfg, preferences.validate({})
        )
        self.idx.close()
        self.idx = storage.Index([self.home], self.folder)
        self.addCleanup(self.idx.close)
        self.idx.scan()
        self.assertTrue(ledger.health(self.idx)["ok"])
        self.assertEqual(self.check()["list"][0]["name"], "Recorded")
        self.assertEqual(self.report(task=k).detail()["bill"]["n"], 70)

    def regular(self, a, b):
        q = reports.Report(self.folder, self.cfg, {}, dict(route="reports", a=a, b=b))
        self.addCleanup(q.close)
        return q.query()["summary"]["n"]

    def test_unaligned_range_and_unavailable_task(self):
        a = round((START + timedelta(seconds=10)).timestamp() * 1000)
        x = self.check(a=a, b=a + 4000)
        self.assertEqual(x["summary"]["n"], 8)
        self.assertEqual(self.regular(a, a + 4000), 8)
        with self.assertRaises(ValueError):
            self.report(a=a, b=a + 4000, task=key("alpha", "d")).detail()
