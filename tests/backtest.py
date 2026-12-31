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
from pace import HOUR, analyze, cycles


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
                        w = analyze(series[: i + 1], length, reset, chunks[:k])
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
                                    w["average"],
                                    w["short" if h == 1 else "three"],
                                )
                            ]
                            scores[f"{length}m +{h}h"].append(errors)
                        if hit and hit - now >= HOUR / 2:
                            errors = [
                                abs(min(reset, now + (100 - u) / pace * HOUR) - hit)
                                / HOUR
                                for pace in (w["average"], w["slope"])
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
        samples = synthetic()
    report(evaluate(samples))
