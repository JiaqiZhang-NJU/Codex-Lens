"""Walk-forward evaluation. Only summary statistics go to stdout. No saved log copies."""

from bisect import bisect_left
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from random import Random
from statistics import mean, median
import argparse
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pace import HOUR, cycles, analyze as baseline
from forecasting import analyze, Profile


def synthetic():
    rng = Random(73)
    base = round(datetime(2026, 1, 2, 6).timestamp() * 1000)
    samples = []
    for length, count in [(300, 60), (10080, 8)]:
        for n in range(count):
            start = base + n * (24 if length == 300 else 168) * HOUR
            reset = start + length * 60000
            used = 0
            factor = rng.uniform(0.55, 1.7)
            for step in range(length // 10 + 1):
                t = start + step * 600000
                if step:
                    # A typical work day, an evening session and occasional bursts.
                    hour = datetime.fromtimestamp(t / 1000).hour
                    if length == 300:
                        rate = [8, 29, 31, 17, 24][(step - 1) // 6]
                    else:
                        rate = (
                            1.45
                            if 9 <= hour < 17
                            else 0.9
                            if 19 <= hour < 23
                            else 0.025
                        )
                    noise = rng.uniform(0.4, 1.6) * (3 if rng.random() < 0.03 else 1)
                    used += factor * rate * noise / 6
                samples.append(
                    (t, "pro", [[length, reset, min(100, round(used, 1))]], "example")
                )
                if used >= 100:
                    break
    return sorted(samples)


def independent():
    """Second workload: shifted starts, weekends, random breaks and a midday dip."""
    rng = Random(88121)
    base = round(datetime(2026, 3, 5, 0).timestamp() * 1000)
    rows = []
    for length, count in [(300, 47), (10080, 7)]:
        for n in range(count):
            start = (
                base
                + (n * 24 + rng.randrange(6, 18) if length == 300 else n * 168) * HOUR
            )
            reset = start + length * 60000
            rate = rng.uniform(11, 31) if length == 300 else rng.uniform(1.45, 2.8)
            u = 0
            paused = False
            for k in range(length // 10 + 1):
                t = start + k * HOUR // 6
                if k:
                    d = datetime.fromtimestamp((t - 1) / 1000)
                    if rng.random() < (0.45 if paused else 0.07):
                        paused = not paused
                    if length == 300:
                        pace = rate * (0.75 if k < 5 else 1.3 if k < 15 else 0.93)
                    else:
                        pace = rate * (
                            1 if (8 <= d.hour < 12 or 14 <= d.hour < 19) else 0.12
                        )
                    u += (
                        pace
                        * rng.uniform(0.55, 1.45)
                        * (0.55 if d.weekday() >= 5 else 1)
                        * (0.1 if paused else 1)
                        / 6
                    )
                if k and t != reset and u < 100 and rng.random() < 0.09:
                    continue
                rows.append(
                    (t, "demo", [[length, reset, round(min(100, u), 2)]], "trial")
                )
                if u >= 100:
                    break
    return sorted(rows)


def warnings(samples):
    # Distinct cycles, with decisions made after one or two hours.
    import itertools
    from validation import outcome

    for h in (1, 2):
        stats = [[0] * 4 for _ in range(2)]
        for owner, group in itertools.groupby(
            sorted(samples, key=lambda r: (r[3], r[0])), key=lambda r: r[3]
        ):
            for plan, block in itertools.groupby(group, key=lambda r: r[1]):
                chunks = cycles(list(block)).get(300, [])
                for k, (reset, s) in enumerate(chunks):
                    target = reset - (5 - h) * HOUR
                    i = bisect_left(s, [target])
                    actual = outcome(s, reset)
                    if (
                        actual is None
                        or i >= len(s)
                        or s[i][0] - target > HOUR / 6
                        or s[i][1] >= 100
                    ):
                        continue
                    for j, model in enumerate((baseline, analyze)):
                        w = model(s[: i + 1], 300, reset, chunks[:k])
                        if not w["slope"]:
                            continue
                        early = w["end"] < reset
                        stats[j][(0 if early else 1) + (0 if actual else 2)] += 1
        print(
            f"300m at {h}h   hits, misses, false alarms, correct negatives  {stats[0]} -> {stats[1]}"
        )


def evaluate(samples):
    accounts = defaultdict(list)
    for row in sorted(samples, key=lambda r: r[0]):
        accounts[row[3]].append(row)
    scores = defaultdict(list)
    for rows in accounts.values():
        # Do not bridge plan changes.
        import itertools

        for plan, block in itertools.groupby(rows, key=lambda r: r[1]):
            for length, chunks in cycles(list(block)).items():
                for k, (reset, series) in enumerate(chunks):
                    profile = Profile(
                        length,
                        [
                            (r, s)
                            for r, s in chunks[:k]
                            if r <= series[0][0] and s[-1][0] <= r and len(s) > 1
                        ],
                    )
                    hit = next((t for t, u in series if u >= 100), None)
                    last = 0
                    for i, (now, u) in enumerate(series):
                        if (
                            i < 2
                            or now - last < HOUR / 2
                            or u >= 100
                            or (hit and now >= hit)
                        ):
                            continue
                        w = analyze(series[: i + 1], length, reset, chunks[:k], profile)
                        old = baseline(series[: i + 1], length, reset, chunks[:k])
                        if not w["slope"]:
                            continue
                        last = now
                        for h in [1, 3]:
                            z = bisect_left(series, [now + h * HOUR])
                            if (
                                z >= len(series)
                                or series[z][0] - now - h * HOUR > HOUR / 6
                            ):
                                continue
                            actual, level = series[z]
                            errors = [
                                abs(min(100, u + pace * (actual - now) / HOUR) - level)
                                for pace in (
                                    old["short" if h == 1 else "three"],
                                    w["short" if h == 1 else "three"],
                                )
                            ]
                            scores[f"{length}m +{h}h"].append(errors)
                        if hit and hit - now >= HOUR / 2:
                            errors = [
                                abs(min(reset, now + (100 - u) / pace * HOUR) - hit)
                                / HOUR
                                for pace in (old["slope"], w["slope"])
                            ]
                            scores[f"{length}m depletion"].append(errors)
    return scores


def report(scores):
    for k, values in sorted(scores.items()):
        a, b = zip(*values)
        print(
            f"{k:20s} n={len(a)}  MAE {mean(a):.3f} -> {mean(b):.3f}  median {median(a):.3f} -> {median(b):.3f}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--home",
        type=Path,
        help="Read only this local Codex home instead of the public fixture",
    )
    parser.add_argument(
        "--cache", type=Path, help="Dedicated temporary benchmark index"
    )
    parser.add_argument(
        "--independent", action="store_true", help="Use the separate irregular workload"
    )
    args = parser.parse_args()
    if args.home:
        import logs

        with tempfile.TemporaryDirectory() as td:
            idx = logs.Index([args.home], args.cache or Path(td))
            try:
                idx.scan()
                samples = list(idx.rate_rows())
            finally:
                idx.close()
    else:
        samples = independent() if args.independent else synthetic()
    print("MAE and median absolute errors, v1.4 -> v1.5")
    report(evaluate(samples))
    warnings(samples)
