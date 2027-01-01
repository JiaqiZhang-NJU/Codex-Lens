"""Read failures must preserve previous observations without claiming success."""

from contextlib import closing
from datetime import timedelta
from unittest import TestCase
from unittest.mock import patch

import zstandard
import ledger
import storage
import test_database as fx
import app


class RebuildSafety(TestCase):
    setUp = fx.Database.setUp

    def archive(self):
        self.idx.retention = -1
        dest = self.home / "archived_sessions" / "one.jsonl.zst"
        dest.parent.mkdir()
        packed = zstandard.ZstdCompressor().compress(self.log.read_bytes())
        dest.write_bytes(packed)
        self.log.rename(self.home / "moved")
        # Only the compressed source should remain for this case.
        self.idx.retention = 0
        self.idx.scan()
        self.idx.retention = -1
        self.assertEqual(len(self.idx.files), 1)
        return dest, packed

    def test_corrupt_archive_rebuild_reconnect(self):
        dest, packed = self.archive()
        for bad in (packed[:-3], b"invalid archive", b""):
            dest.write_bytes(bad)
            self.idx.scan()
            self.assertEqual(self.idx.stats()["records"], 65)
            self.assertTrue(self.idx.errors)
            self.idx.clear()
            self.idx.scan()
            check = ledger.health(self.idx)
            self.assertEqual((check["rows"], check["total"]), (65, 7150))
            self.assertFalse(check["ok"])
            self.assertTrue(check["integrity"])
            dest.write_bytes(packed)
            self.idx.scan()
            self.assertEqual(self.idx.stats()["records"], 65)
            self.assertTrue(ledger.health(self.idx)["ok"])

    def test_interrupted_rebuild_and_unreadable_source(self):
        self.idx.retention = -1
        self.idx.clear()
        with patch("storage.logs.parse_file", side_effect=PermissionError):
            self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 65)
        self.assertFalse(ledger.health(self.idx)["ok"])
        self.idx.clear()
        self.idx.scan(stop=lambda: True)
        with closing(storage.Index([self.home], self.root)) as after:
            self.assertEqual(after.stats()["records"], 65)

    def test_rebuild_honors_shorter_live_log(self):
        self.idx.retention = -1
        self.log.write_bytes(self.meta + fx.item(self.first))
        self.idx.clear()
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 65)
        with self.log.open("ab") as f:
            f.write(fx.item(self.first + timedelta(hours=2)))
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 66)

    def test_settings_conflict_and_disjoint_changes(self):
        m = app.Monitor(self.root, [self.home])
        v = m.status()["settingsVersion"]

        def update(k, old, new):
            return m.patch_settings(dict(version=v, changes={k: new}, before={k: old}))

        update("anonymousExport", False, True)
        result = update("monthly", 0, 32)
        self.assertTrue(result["settings"]["anonymousExport"])
        self.assertEqual(result["settings"]["monthly"], 32)
        with self.assertRaises(app.Conflict):
            update("monthly", 0, 33)
        self.assertEqual(m.settings["monthly"], 32)
        with self.assertRaises(ValueError):
            update("unknown", 0, 1)

    def test_multi_frame_archive(self):
        dest, packed = self.archive()
        part = fx.item(self.first + timedelta(days=1))
        dest.write_bytes(packed + zstandard.ZstdCompressor().compress(part))
        self.idx.scan()
        self.assertEqual(self.idx.stats()["records"], 66)
        self.assertTrue(ledger.health(self.idx)["ok"])
