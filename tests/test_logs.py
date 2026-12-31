import json
import tempfile
import sys
from pathlib import Path
import unittest
import zstandard

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import logs
import metrics

TS = "2026-12-31T01:00:00.000Z"


def event(kind, payload=None, ts=TS):
    return (
        json.dumps(
            dict(timestamp=ts, type=kind, payload=payload or {}), ensure_ascii=False
        )
        + "\n"
    ).encode()


def meta(sid, **opts):
    return event(
        "session_meta", dict(id=sid, cwd="C:/tmp/test", model_provider="openai", **opts)
    )


def context(model="gpt-6.3-astra"):
    return event("turn_context", dict(turn_id="abc", model=model, effort="high"))


def usage(i, c, o, q, w=0):
    return dict(
        input_tokens=i,
        cached_input_tokens=c,
        output_tokens=o,
        reasoning_output_tokens=q,
        cache_write_input_tokens=w,
        total_tokens=i + o,
    )


def call(last, cum=None, limits=None, ts=TS):
    return event(
        "event_msg",
        dict(
            type="token_count",
            info={"last_token_usage": last, "total_token_usage": cum},
            rate_limits=limits,
        ),
        ts,
    )


u = usage(200, 40, 50, 20, 10)
two = usage(400, 80, 100, 40, 20)


class LocalIndex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.live = self.root / "sessions" / "year"
        self.arc = self.root / "archived_sessions"
        self.arc.mkdir()
        self.live.mkdir(parents=True)
        self.path = self.live / "rollout-test.jsonl"
        self.db = logs.Index([self.root], self.root)

    def tearDown(self):
        self.db.close()
        self.tmp.cleanup()

    def scan(self):
        self.db.scan()
        return self.db.snapshot()

    def test_empty_and_single(self):
        self.assertEqual(self.scan()[0], [])
        secret = "DO_NOT_STORE"
        self.path.write_bytes(
            meta("test")
            + context()
            + event("response_item", dict(text=secret))
            + call(u, u)
        )
        sessions, _, stats = self.scan()
        self.assertEqual(sessions[0]["calls"][0][4:9], [200, 40, 10, 50, 20])
        self.assertNotIn(secret, str(self.db.files))
        self.assertFalse(self.db.scan())
        self.db.close()
        self.db = logs.Index([self.root], self.root)
        self.assertEqual(self.scan()[0], sessions)
        self.assertNotIn(
            secret, (self.root / "usage.db").read_bytes().decode("utf8", "ignore")
        )

    def test_incremental_partial_and_rewrite(self):
        self.path.write_bytes(meta("a") + context() + call(u, u) + call(u, two)[:58])
        ss, _, _ = self.scan()
        self.assertEqual(len(ss[0]["calls"]), 1)
        self.assertLess(self.db.files[self.path]["offset"], self.path.stat().st_size)
        with self.path.open("ab") as f:
            f.write(call(u, two)[58:])
        ss, _, _ = self.scan()
        self.assertEqual(len(ss[0]["calls"]), 2)
        self.path.write_bytes(
            meta("b")
            + context()
            + call(u, u)
            + event("response_item", dict(text="a" * 555))
        )
        ss, _, _ = self.scan()
        self.assertEqual(ss[0]["id"], "b")
        self.assertEqual(len(ss[0]["calls"]), 1)
        self.path.write_bytes(meta("c") + context() + call(u, u).rstrip())
        self.assertEqual(self.scan()[0][0]["id"], "c")
        self.path.unlink()
        self.assertEqual(len(self.scan()[0]), 0)

    def test_unchanged_repeat_reset_and_fallback(self):
        self.path.write_bytes(
            meta("a")
            + context()
            + call(u, u)
            + call(u, u)
            + call(None, two)
            + call(u, u)
        )
        ss, _, st = self.scan()
        self.assertEqual(len(ss[0]["calls"]), 3)
        self.assertEqual([st[k] for k in ["repeats", "resets", "fallback"]], [1, 1, 1])
        self.assertEqual(ss[0]["calls"][1][4:9], [200, 40, 10, 50, 20])

    def test_child_fork_archive_and_duplicate(self):
        self.path.write_bytes(meta("a") + context() + call(u, u))
        blob = (
            meta(
                "b",
                parent_thread_id="a",
                forked_from_id="a",
                source={"subagent": {"thread_spawn": {}}},
            )
            + meta("a")
            + context()
            + call(u, u)
            + call(u, two)
        )
        (self.arc / "child.jsonl.zst").write_bytes(
            zstandard.ZstdCompressor().compress(blob)
        )
        (self.live / "copy.jsonl").write_bytes(meta("a") + context() + call(u, u))
        ss, _, st = self.scan()
        self.assertEqual(len(ss), 2)
        self.assertEqual(
            [st[k] for k in ["inherited", "duplicates", "compressed", "archived"]],
            [1, 1, 1, 1],
        )
        child = next(s for s in ss if s["kind"] == "agent")
        self.assertEqual(len(child["calls"]), 1)
        self.assertEqual(child["parent"], "a")
        self.assertTrue(child["archive"])

    def test_unknown_parent_does_not_bill_cumulative(self):
        self.path.write_bytes(
            meta("fork", forked_from_id="missing") + context() + call(u, two)
        )
        ss, _, _ = self.scan()
        self.assertEqual(ss[0]["calls"][0][4], 200)

    def test_rates_can_change_without_call(self):
        r = {
            "limit_id": "codex",
            "primary": dict(window_minutes=300, used_percent=11, resets_at=1798800000),
        }
        self.path.write_bytes(
            meta("a") + context() + call(u, u) + call(u, u, r) + call(None, None, r)
        )
        ss, q, _ = self.scan()
        self.assertEqual(len(q), 2)
        self.assertEqual(len(ss[0]["calls"]), 1)

    def test_models_and_names(self):
        raw = meta("a") + context() + call(u, u)
        raw += event(
            "event_msg",
            dict(
                type="thread_settings_applied",
                thread_settings=dict(service_tier="priority"),
            ),
        )
        raw += context("test-2") + call(u, two)
        self.path.write_bytes(raw)
        (self.root / "session_index.jsonl").write_text(
            '{"id":"a","thread_name":"小组测试"}', encoding="utf-8"
        )
        ss, _, _ = self.scan()
        self.assertEqual(ss[0]["title"], "小组测试")
        self.assertEqual(ss[0]["calls"][1][1:4], ["test-2", "high", "priority"])
        self.assertEqual(ss[0]["calls"][0][1], "gpt-6.3-astra")

    def test_provider_switch_and_pseudonymous_accounts(self):
        limits = dict(
            limit_id="codex",
            plan_type="pro",
            primary=dict(window_minutes=300, used_percent=18, resets_at=1798800000),
        )
        self.path.write_bytes(
            meta("a", creator_account_id="account-never-on-disk")
            + context()
            + call(u, u, limits)
            + event(
                "event_msg",
                dict(
                    type="thread_settings_applied",
                    thread_settings=dict(
                        model_provider_id="custom",
                        auth_mode="api_key",
                        model="deepseek-v4-flash",
                        service_tier="priority",
                    ),
                ),
            )
            + call(u, two)
            + event(
                "turn_context",
                dict(
                    account_id="second-account",
                    model_provider="openai",
                    model="gpt-6.3-astra",
                    cwd="D:/p",
                ),
            )
            + call(u, None, limits)
        )
        ss, q, _ = self.scan()
        a, b, c = ss[0]["calls"]
        self.assertEqual(
            (a[11], a[13], b[11], b[13], b[3]),
            ("openai", "plan", "custom", "api", "priority"),
        )
        self.assertEqual(c[14], "D:/p")
        self.assertNotEqual(a[12], c[12])
        self.assertNotIn("account-never-on-disk", str(self.db.files))
        self.assertEqual(len(metrics.accounts(q, ss)), 2)
        self.assertEqual([r[3] for r in q], [a[12], c[12]])

    def test_unknown_and_missing(self):
        self.path.write_bytes(meta("a") + context() + call(u, u) + call(None, None))
        ss, _, st = self.scan()
        self.assertEqual(ss[0]["calls"][0][13], "unknown")
        self.assertEqual(st["missing"], 1)

    def test_partial_copies_union_and_conflict(self):
        base = meta("a") + context()
        self.path.write_bytes(
            base + call(u, u) + call(u, two, ts="2026-12-31T01:04:00Z")
        )
        (self.arc / "subset.jsonl").write_bytes(
            base + call(u, u) + call(u, two, ts="2026-12-31T01:05:00Z")
        )
        (self.arc / "conflict.jsonl").write_bytes(base + call(two, two))
        ss, _, st = self.scan()
        self.assertEqual(len(ss[0]["calls"]), 3)
        self.assertEqual(st["merged"], 1)
        self.assertEqual(st["conflicts"], 1)
        self.assertFalse(self.db.scan())
        self.assertEqual(self.db.snapshot()[0], ss)

    def test_invalid_and_compressed_error(self):
        self.path.write_bytes(
            meta("a") + context() + call(usage(100, 200, 3, 2)) + call(u, u)
        )
        (self.arc / "bad.jsonl.zst").write_bytes(b"invalid" * 50)
        ss, _, st = self.scan()
        self.assertEqual(len(ss[0]["calls"]), 1)
        self.assertEqual(st["bad"], 1)
        self.assertEqual(len(st["errors"]), 1)


class Quota(unittest.TestCase):
    def test_slope_and_accounts(self):
        t = 1800000000000
        h = 3600000

        def sample(n, u, account="a", r=0):
            return (
                t + n * h,
                "pro",
                [[10080, t + 100 * h + r, u]],
                account,
            )

        q = metrics.forecast(
            [
                sample(0, 10),
                sample(1, 13),
                sample(2, 15, "b"),
                sample(3, 20, "a", 1000),
            ],
            [
                dict(
                    kind="main",
                    provider="openai",
                    _account="a",
                    calls=[[t + 1, "gpt-6.3-astra", "", "", 600, 0, 0, 400]],
                ),
                dict(
                    kind="review",
                    provider="openai",
                    _account="a",
                    calls=[[t + 1, "gpt-6.3-astra", "", "", 200, 0, 0, 300]],
                ),
            ],
        )
        w = q["windows"][0]
        self.assertEqual(w["count"], 3)
        self.assertEqual(w["end"], t + 27 * h)
        self.assertEqual(w["tokens"], 8000)

    def test_reset_cycle_and_sparse_data(self):
        t = 1800000000000
        h = 3600000
        samples = [
            (t + dt, "plus", [[300, t + end, used]], "")
            for dt, end, used in [(-h, -1000, 90), (0, h, 5), (5, h, 5), (10, h, 30)]
        ]
        w = metrics.forecast(samples, [])["windows"][0]
        self.assertIsNone(w["slope"])
        self.assertIsNone(w["tokens"])
        self.assertIsNone(metrics.forecast([], []))

    def test_invalid_settings(self):
        for d in [
            None,
            {"rates": {"gpt": [0, 1]}},
            {"monthly": -2},
            {"monthly": float("nan")},
            {"rates": {"x": [None, 1, 2]}},
        ]:
            with self.assertRaises(ValueError):
                metrics.settings(d)
        self.assertEqual(
            metrics.settings({"rates": {"a": [1, 0, 2]}, "theme": "bad"})["theme"],
            "light",
        )


if __name__ == "__main__":
    unittest.main()
