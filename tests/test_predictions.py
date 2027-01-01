"""Prequential, single-account forecasting and the local prediction journal."""

from copy import deepcopy
from unittest import TestCase
import adaptive
import forecasting
import journal
import metrics
from pace import HOUR as H

START = 1798423200000


def cycle(day, scale=1):
    t = START + day * 24 * H
    return t + 5 * H, [
        [t + i * H // 6, min(100, round(i * 2.8 * scale, 2))] for i in range(31)
    ]


def quota(data, plan="pro", account="a", reset=START + 5 * H):
    samples = [(t, plan, [[300, reset, u]], account) for t, u in data]
    return metrics.forecast(samples, []), samples


class Adaptive(TestCase):
    def test_repeated_reset_is_one_cycle_and_has_no_future_information(self):
        r, s = cycle(-1)
        f, z = cycle(1)
        got = adaptive.distinct(
            [(r, s[:4]), (r + 100, s), (f, z), (r, [[r - 50, 1], [r + 10, 2]])], START
        )
        self.assertEqual(got, [(r + 100, s)])
        self.assertEqual(adaptive.distinct([(f, z)], START), [])

    def test_overlapping_reset_spans_cannot_train_each_other(self):
        r, s = cycle(-1)
        later = (r + H, [[t + H, u] for t, u in s])
        self.assertEqual(adaptive.distinct([(r, s), later], START), [later])

    def test_signal_is_as_of_the_forecast(self):
        r, s = cycle(0)
        s = s[:7]
        t = s[-1][0]
        signals = adaptive.Signals(
            [
                (t - 5000, "one", "agent"),
                (t - 30000, "two", "agent"),
                (t + 1, "three", "agent"),
            ]
        )
        self.assertEqual(
            signals.at(s, 0.9), dict(mode="parallel", calls=2, agents=2, bins=1)
        )
        self.assertEqual(adaptive.Signals().at(s, 0.05)["mode"], "missing")
        self.assertEqual(
            adaptive.Signals([(t - i * 60000, "m", "main") for i in range(20)]).at(
                s, 1
            )["mode"],
            "steady",
        )

        def prediction(events):
            w = forecasting.analyze(s, 300, r)
            return adaptive.Pool(300, events).predict(w, s)

        self.assertEqual(
            prediction(adaptive.Signals()),
            prediction(adaptive.Signals([(t + 1, "x", "agent")])),
        )

    def test_sparse_week_uses_observed_gaps_and_dynamic_weights(self):
        r = START + 168 * H
        s = [[START + h * H, u] for h, u in [(21, 32), (23, 42), (60, 58), (63, 60)]]
        m = adaptive.Pool(10080)

        def window():
            return m.predict(forecasting.analyze(s, 10080, r), s)

        w = window()
        self.assertEqual(w["coverage"], 0)
        self.assertGreater(w["slope"], 0)
        self.assertIsNone(w["adaptive"]["intervals"]["one"]["band"])

        def weights(w):
            return {z["model"]: z["weight"] for z in w["adaptive"]["models"]["one"]}

        old = weights(w)
        self.assertGreater(old["sparse"], 0)
        for k in adaptive.MODELS:
            m.errors["one"][k] = [0.05 if k == "recent" else 12] * 15
        new = weights(window())
        self.assertGreater(new["recent"], old["recent"])
        self.assertAlmostEqual(sum(new.values()), 1, places=3)

    def test_intervals_are_fitted_on_independent_past_cycles(self):
        past = [cycle(i, 1 + i % 3 * 0.15) for i in range(-20, 0)]
        r, s = cycle(0)
        m = adaptive.fit(300, past)
        w = m.predict(forecasting.analyze(s[:7], 300, r, past), s[:7])
        self.assertEqual(w["adaptive"]["cycles"], 20)
        d = w["adaptive"]["intervals"]["one"]
        self.assertGreaterEqual(d["n"], 8)
        self.assertLessEqual(d["band"][0], d["point"])
        self.assertLessEqual(d["point"], d["band"][1])
        self.assertGreater(w["validation"]["one"]["bands"], 0)
        self.assertIsNotNone(w["validation"]["one"]["median"])
        self.assertLessEqual(
            w["adaptive"]["intervals"]["one"]["point"],
            w["adaptive"]["intervals"]["three"]["point"],
        )

    def test_no_live_history_from_an_old_replay(self):
        data = cycle(0)[1][:7]
        q, samples = quota(data)
        records = []
        journal.update(records, q, samples, START + 10 * H)
        self.assertFalse(records)
        self.assertEqual(q["windows"][0]["journal"]["n"], 0)

    def test_journal_matches_unchanged_prediction_only_once(self):
        rows = cycle(0)[1]
        q, samples = quota(rows[:7])
        entries = []
        now = rows[6][0] + 1000
        journal.update(entries, q, samples, now)
        self.assertEqual(len(entries), 1)
        original = deepcopy(entries[0]["points"])
        journal.update(entries, q, samples, now + 100)
        self.assertEqual(len(entries), 1)
        q, samples = quota(rows)
        journal.update(entries, q, samples, START + 5 * H)
        report = q["windows"][0]["journal"]
        self.assertEqual(report["stats"]["one"]["n"], 1)
        self.assertEqual(report["stats"]["three"]["n"], 1)
        self.assertEqual(report["alerts"]["n"], 1)
        self.assertEqual(report["stats"]["end"]["n"], 0)
        self.assertEqual(entries[0]["points"], original)
        self.assertAlmostEqual(
            report["stats"]["one"]["error"],
            abs(original["one"]["prediction"] - rows[12][1]),
            places=3,
        )
        self.assertEqual(len(report["models"]["one"]), 7)

    def test_no_matching_different_plan_account_topup_or_late_observation(self):
        rows = cycle(0)[1]
        q, samples = quota(rows[:7])
        entries = []
        journal.update(entries, q, samples, START + H)
        for opts in ({"account": "b"}, {"plan": "other"}, {"reset": START + 6 * H}):
            altered, points = quota(rows, **opts)
            journal.update(entries, altered, points, START + 5 * H)
        reset = rows[:7] + [[START + H + 600000, 0]] + rows[12:14]
        missing = rows[:7] + rows[14:16]
        for data in (reset, missing):
            altered, points = quota(data)
            journal.update(entries, altered, points, START + 4 * H)
        self.assertEqual(entries[0]["observed"], {})

    def test_abrupt_exhaustion_and_missed_warnings(self):
        rows = cycle(0)[1][:7]
        q, samples = quota(rows)
        entries = []
        journal.update(entries, q, samples, START + H)
        rows.append([START + 2 * H, 100])
        q, samples = quota(rows)
        journal.update(entries, q, samples, START + 2 * H)
        self.assertEqual(entries[0]["observed"]["end"][1], 1)
        summary = q["windows"][0]["journal"]
        self.assertEqual(summary["alerts"]["missed"] + summary["alerts"]["hits"], 1)
        self.assertEqual(summary["stats"]["end"]["n"], 1)
