"""Numerical contracts independent of the benchmark generator."""

from datetime import datetime
import unittest
from pace import HOUR, analyze as previous
from forecasting import Profile, analyze
from validation import diagnostics, probability, outcome, habits
import metrics

T = round(datetime(2026, 2, 2, 9).timestamp() * 1000)


def cycle(day, scale=1, steps=30):
    start = T + day * 24 * HOUR
    rows = [[start, 0]]
    for i in range(steps):
        used = rows[-1][1] + [1, 4, 5, 2, 3][i // 6] * scale
        rows.append([start + (i + 1) * HOUR // 6, min(100, used)])
        if used >= 100:
            break
    return start + 5 * HOUR, rows


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.past = [cycle(n, (0.61, 0.83, 1.35, 1.49)[n % 4]) for n in range(28)]
        self.reset, self.series = cycle(28, 1.37, 12)

    def test_causal_pred_and_bands(self):
        r, s = self.reset, self.series
        f = analyze(s, 300, r, self.past)
        self.assertEqual(f, analyze(s, 300, r, self.past + [cycle(29, 100)]))
        self.assertTrue(f["weight"] > 0.9)
        f = diagnostics(f, s, self.past)
        self.assertEqual(f["coverage"], 1)
        self.assertEqual(len(f["scenarios"]), 3)
        self.assertEqual(f["scenarios"][1]["end"], f["end"])
        self.assertLess(f["scenarios"][2]["end"], f["end"])
        self.assertGreater(f["scenarios"][0]["left"], 0)
        self.assertGreater(f["validation"]["probability"], 75)
        self.assertGreater(f["validation"]["scored"], 0)
        self.assertEqual(f["curve"][-1], [f["end"], 100])
        self.assertTrue(
            all(
                a[0] < b[0] and a[1] <= b[1] for a, b in zip(f["curve"], f["curve"][1:])
            )
        )

    def test_limited_data_and_overlapping_cycle(self):
        s = self.series
        f = analyze(s, 300, self.reset)
        self.assertEqual(f["short"], previous(s, 300, self.reset)["short"])
        diagnostics(f, s, [])
        self.assertEqual(f["confidence"], "有限")
        self.assertIsNone(f["validation"]["one"]["error"])
        self.assertIsNone(f["validation"]["probability"])
        self.assertIsNone(outcome(s, self.reset))
        self.assertTrue(outcome(s + [[self.reset - HOUR, 100]], self.reset))
        self.assertFalse(outcome(s + [[self.reset, 100]], self.reset))

    def test_calibration_uses_distinct_labeled_outcomes(self):
        sparse = [(120, True)] * 7 + [(41, False)] * 8
        self.assertIsNone(probability(sparse, 123)[0])
        self.assertIsNone(probability([(120, True)] * 50, 121)[0])
        self.assertEqual(probability(sparse + [(117, False)], 121), (0.8, 8))

    def test_sparse_samples_and_reset(self):
        r, s = self.reset, self.series
        p = analyze(s[::6], 300, r, self.past)
        self.assertEqual(p["weight"], 0)
        p = analyze(s + [[r, 80]], 300, r, self.past)
        diagnostics(p, s + [[r, 80]], self.past)
        self.assertIsNone(p["end"])
        self.assertFalse(p["scenarios"])

    def test_weekend_and_hour_profiles(self):
        f = Profile(300, [cycle(n, 0.9 if n % 7 < 5 else 1.35) for n in range(20)])
        self.assertTrue(f.curve)
        work, weekend = habits([], f.previous)
        self.assertIsNotNone(work[9])
        self.assertIsNotNone(weekend[9])
        self.assertAlmostEqual(work[9], 5.4)
        self.assertAlmostEqual(weekend[9], 8.1)
        self.assertIsNone(work[0])
        # Opposite peak hours must remain distinguishable after normalization.
        series = [cycle(n, 1) for n in range(28)]
        for n, (_, s) in enumerate(series):
            if n % 7 >= 5:
                for i, row in enumerate(s):
                    row[1] = min(99, i * 1.5 + min(i, 6) * 5)
        f = Profile(300, series)
        self.assertGreater(f.curve[1, 0], f.curve[0, 0])

    def test_account_tier_isolation(self):
        rows = [(t, "pro", [[300, r, u]], "a") for r, s in self.past for t, u in s]
        rows.extend((t, "plus", [[300, self.reset, u]], "a") for t, u in self.series)
        w = metrics.forecast(rows, [])["windows"][0]
        self.assertEqual(w["validation"]["cycles"], 0)
        self.assertEqual(w["weight"], 0)
        self.assertFalse(w["history"])

    def test_replay_without_fresh_profile(self):
        r, s = self.reset, self.series[:1]
        w = diagnostics(analyze(s, 300, r, self.past), s, self.past)
        self.assertFalse(w["scenarios"])
        self.assertGreater(w["validation"]["three"]["n"], 0)
        self.assertIsNone(w["validation"]["probability"])
        self.assertEqual(w["confidence"], "暂无")
