"""Disposable fixtures for book retention, privacy, price changes and backup migration."""

import csv
import io
import zipfile
from datetime import datetime, timedelta
import unittest
import test_database as fixtures
from test_database import item
import ledger
import metrics
import vault
import maintenance


class Book(unittest.TestCase):
    setUp = fixtures.Database.setUp
    report = fixtures.Database.report

    def test_retention_rebuild_reconnect_and_expiry(self):
        self.idx.retention = -1
        hold = self.home / "removed"
        self.log.rename(hold)
        self.idx.scan()
        self.assertEqual(self.idx.stats()["retained"], 1)
        self.assertEqual(len(ledger.history(self.idx)), 1)
        self.idx.clear()
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 65)
        hold.rename(self.log)
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 65)
        self.assertEqual(ledger.history(self.idx), [])
        self.log.rename(hold)
        self.idx.scan()
        self.idx.retention = 30
        self.idx.files[self.log]["keptAt"] = 1
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 0)
        self.assertTrue(hold.is_file())

    def test_file_rotation_keeps_the_missing_tail(self):
        self.idx.retention = -1
        self.log.write_bytes(self.meta + item(self.first))
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 65)
        self.assertTrue(ledger.health(self.idx)["ok"])
        self.assertEqual(len(ledger.history(self.idx)), 1)

    def test_delete_one_kept_source(self):
        self.idx.retention = -1
        self.log.rename(self.home / "offline")
        self.idx.scan()
        row = ledger.history(self.idx)[0]
        ledger.discard(self.idx, row["key"])
        self.assertEqual(self.idx.stats()["records"], 0)
        self.assertTrue(ledger.health(self.idx)["ok"])
        with self.assertRaises(ValueError):
            ledger.discard(self.idx, row["key"])

    def test_backup_zip_duplicate_and_incremental(self):
        safety = maintenance.backup(self.idx, self.cfg, {})
        out = io.BytesIO()
        vault.export(self.root, safety, out)
        loaded = vault.load(self.root, out)
        self.assertNotEqual(safety, loaded)
        self.assertEqual(ledger.merge(self.idx, loaded, self.cfg, {})["added"], 0)
        self.log.write_bytes(self.meta + item(self.first))
        self.idx.scan()
        self.assertEqual(ledger.merge(self.idx, loaded, self.cfg, {})["added"], 64)
        self.assertEqual(ledger.merge(self.idx, loaded, self.cfg, {})["added"], 0)
        self.assertEqual(self.idx.stats()["records"], 65)
        self.assertTrue(ledger.health(self.idx)["ok"])
        self.idx.clear()
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 65)
        vault.remove(self.root, loaded)
        self.assertTrue((self.root / "backups" / safety).exists())
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("../usage.db", b"bad")
        with self.assertRaises(ValueError):
            vault.load(self.root, bad)

    def test_schedule_and_manual_protection(self):
        hold = maintenance.backup(self.idx, self.cfg, {})
        cfg = {**self.cfg, "copies": 2, "schedule": "daily"}
        for i in (0, 0, 1, 2, 3):
            vault.scheduled(self.idx, cfg, {}, datetime(2026, 1, 1) + timedelta(days=i))
        items = maintenance.backups(self.root)
        self.assertEqual(len(items), 3)
        self.assertEqual(items[-1]["id"], hold)
        cfg["schedule"] = "weekly"
        for i in range(3):
            vault.scheduled(self.idx, cfg, {}, datetime(2026, 1, 5) + timedelta(days=i))
        self.assertEqual(
            sum(x["period"] == "2026-W02" for x in maintenance.backups(self.root)), 1
        )
        with self.assertRaises(ValueError):
            vault.remove(self.root, hold, True)

    def test_dated_prices_are_per_call_including_csv(self):
        a = datetime(2026, 12, 31, 23, 59, 59).astimezone()
        self.log.write_bytes(self.meta + item(a) + item(a + timedelta(seconds=1)))
        self.idx.scan()
        normal = self.report().query()["summary"]["cost"] / 2
        self.cfg["priceHistory"] = {"gpt-test": {"2027-01-01": [4, 2, 10]}}
        q = self.report()
        self.assertAlmostEqual(q.query()["summary"]["cost"], normal * 3)
        fp = io.StringIO()
        q.csv(fp)
        costs = [float(r[17]) for r in list(csv.reader(io.StringIO(fp.getvalue())))[1:]]
        self.assertAlmostEqual(costs[0], normal)
        self.assertAlmostEqual(costs[1], normal * 2)
        with self.assertRaises(ValueError):
            metrics.settings({"priceHistory": {"gpt-test": {"2026-02-30": [1, 2, 3]}}})

    def test_check_repair_aliases_and_private_export(self):
        self.cfg["projectLabels"] = {"c:/demo": "AgentLab"}
        self.assertEqual(
            self.report(route="projects", search="agentlab").query()["found"], 1
        )
        self.cfg["anonymousExport"] = True
        fp = io.StringIO()
        self.report().csv(fp)
        rows = list(csv.reader(io.StringIO(fp.getvalue())))[1:]
        self.assertEqual(sum(int(r[16]) for r in rows), 7150)
        self.assertTrue(
            all(all(not r[i] for i in (1, 2, 3, 4, 6, 8, 9, 19)) for r in rows)
        )
        self.idx.db.execute("UPDATE hourly SET i=0")
        self.idx.db.commit()
        self.assertFalse(ledger.health(self.idx)["ok"])
        self.idx.clear()
        self.idx.scan()
        self.assertTrue(ledger.health(self.idx)["ok"])
