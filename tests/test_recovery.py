"""Fault injection in isolated databases. No access to the user's home."""

from contextlib import closing
import subprocess
import sys
import csv
import io
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

import ledger
import maintenance
import metrics
import recovery
import storage
import test_database as fx


class Recovery(TestCase):
    setUp = fx.Database.setUp
    report = fx.Database.report

    def rebuild(self, action="repair", stop=lambda: False, key=None):
        return recovery.rebuild(self.idx, action, lambda *a: None, stop, self.cfg, key)

    def original(self):
        with closing(storage.Index([self.home], self.root)) as check:
            x = recovery.summary(check)
            self.assertEqual(
                (x["rows"], x["total"], x["sessions"], x["tasks"]), (65, 7150, 1, 1)
            )
            self.assertTrue(ledger.health(check)["ok"])

    def test_no_disk_space(self):
        with patch("shutil.disk_usage", return_value=SimpleNamespace(free=5)):
            self.assertRaises(OSError, self.rebuild)
        self.original()

    def test_power_loss_while_validating(self):
        with patch("ledger.health", side_effect=RuntimeError("aborted")):
            self.assertRaises(RuntimeError, self.rebuild)
        self.original()
        self.assertFalse(list(self.root.glob("rebuild-*")))

    def test_abrupt_exit_in_private_database(self):
        # Abort only this test's subprocess after staging and before replacing any rows.
        probe = """
import os,sys,storage,recovery,ledger
from pathlib import Path
p=Path(sys.argv[1])
idx=storage.Index([p/"codex"],p)
def checkpoint(candidate):
    assert candidate.folder != idx.folder
    assert candidate.stats()["records"]==65
    os._exit(83)
ledger.health=checkpoint
recovery.rebuild(idx,"repair",lambda *a:None,lambda:False)
"""
        run = subprocess.run(
            [sys.executable, "-c", probe, str(self.root)],
            cwd=Path(__file__).resolve().parents[1],
            timeout=40,
        )
        self.assertEqual(run.returncode, 83)
        self.original()

    def test_stop_before_install(self):
        self.assertRaises(InterruptedError, self.rebuild, stop=lambda: True)
        self.original()

    def test_mismatch_and_offline(self):
        with patch("recovery.ledger.health", return_value={"ok": False}):
            self.assertFalse(self.rebuild()["installed"])
        self.log.parent.rename(self.home / "offline")
        result = self.rebuild()
        self.assertFalse(result["ok"])
        self.assertFalse(result["installed"])
        self.original()

    def test_failed_shrink_and_success(self):
        raw = self.log.read_bytes()
        self.log.write_bytes(self.meta + fx.item(self.first))
        result = self.rebuild("clear")
        self.assertTrue(result["loss"])
        self.assertFalse(result["installed"])
        self.assertEqual(result["after"]["rows"], 1)
        self.original()
        self.log.write_bytes(raw)
        self.assertTrue(self.rebuild("clear")["installed"])
        self.original()

    def test_retry_one_source_only(self):
        extra = self.log.with_name("extra.jsonl")
        extra.write_bytes(self.log.read_bytes())
        self.idx.scan()
        info = recovery.sources(self.idx, True)
        self.assertNotIn("demo.jsonl", str(info))
        self.assertEqual(len(info["items"]), 2)
        self.assertRaises(ValueError, self.rebuild, "retrySource", key=str(self.log))
        with patch("storage.logs.parse_file", wraps=storage.logs.parse_file) as reader:
            key = recovery.source_id(self.log)
            result = self.rebuild("retrySource", key=key)
            self.assertTrue(result["installed"])
            self.assertEqual([x.args[0] for x in reader.call_args_list], [self.log])
        self.original()

    def test_drill_and_modified_backup(self):
        name = maintenance.backup(self.idx, self.cfg, {})
        self.assertEqual(
            recovery.drill(self.root, name)["restored"], recovery.summary(self.idx)
        )
        path = Path(self.root) / "backups" / name / "view.json"
        path.write_bytes(b"changed")
        self.assertRaises(ValueError, recovery.drill, self.root, name)
        self.assertFalse(list(self.root.glob("drill-*")))
        self.original()

    def test_columns_and_private_restore(self):
        for bad in ([], [0, 0], [True], [-1], [21], [2.0]):
            self.assertRaises(ValueError, metrics.settings, {"exportColumns": bad})
        name = maintenance.backup(self.idx, self.cfg, {})
        cfg = metrics.settings(dict(privateMode=True, exportColumns=[16, 0, 1, 2]))
        self.assertTrue(cfg["anonymousExport"] and cfg["hideNames"])
        fp = io.StringIO()
        self.assertEqual(self.report().csv(fp, cfg, preview=True), 3)
        rows = list(csv.reader(io.StringIO(fp.getvalue().lstrip("\ufeff"))))
        self.assertEqual(rows[0], ["本地时间", "项目目录", "会话 ID", "总 Token"])
        self.assertTrue(all(len(r[0]) == 10 and r[1:3] == ["", ""] for r in rows[1:]))
        restored, _, _ = maintenance.restore(self.idx, name, cfg, {})
        for k in ("privateMode", "exportColumns", "hideNames", "anonymousExport"):
            self.assertEqual(restored[k], cfg[k])
