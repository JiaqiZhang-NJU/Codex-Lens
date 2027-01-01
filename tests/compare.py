"""Compare shipped v1.7 against the new model on exactly the same eligible observations."""

import argparse
from collections import defaultdict
from contextlib import closing
from itertools import groupby
from pathlib import Path
from statistics import mean, median
from tempfile import TemporaryDirectory
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import adaptive
import forecasting
import pace
import storage
from backtest import synthetic, independent

H = pace.HOUR


def evaluate(data, db=None):
    scores = defaultdict(list)
    for name, rows in groupby(
        sorted(data, key=lambda x: (x[3], x[0])), key=lambda r: r[3]
    ):
        for plan, block in groupby(rows, key=lambda r: r[1]):
            batch = list(block)
            signals = (
                adaptive.from_db(db, name, batch[0][0]) if db else adaptive.Signals()
            )
            for length, chunks in pace.cycles(batch).items():
                if length not in (300, 10080):
                    continue
                model = adaptive.Pool(length, signals)
                for k, (r, series) in enumerate(chunks):
                    if len(series) < 3:
                        continue
                    hit = next((t for t, u in series if u >= 100), None)
                    prev = 0
                    past = adaptive.distinct(chunks[:k], series[0][0])
                    if model.cycles != past:
                        if (
                            len(past) == len(model.cycles) + 1
                            and model.cycles == past[:-1]
                        ):
                            model.finish(*past[-1])
                        else:
                            model = adaptive.fit(length, past, signals)
                    profile = forecasting.Profile(length, past)
                    for i, (t, u) in enumerate(series):
                        if i < 2 or u >= 100 or t - prev < H / 2 or (hit and t >= hit):
                            continue
                        seq = series[: i + 1]
                        old = forecasting.analyze(seq, length, r, chunks[:k], profile)
                        if not old["slope"]:
                            continue
                        prev = t
                        actual = adaptive.levels(series, r, t)
                        if hit and hit >= t + H / 2:
                            actual["end"] = (hit, (hit - t) / H)
                        if not actual:
                            continue
                        new = model.predict(
                            forecasting.analyze(seq, length, r, past, profile),
                            seq,
                            False,
                        )
                        for key, (ts, value) in actual.items():

                            def error(w):
                                if key == "end":
                                    return abs((min(r, w["end"]) - ts) / H)
                                return abs(
                                    min(
                                        100,
                                        u
                                        + (ts - t)
                                        / H
                                        * w["short" if key == "one" else "three"],
                                    )
                                    - value
                                )

                            d = new["adaptive"]["intervals"][key]
                            band = d["band"]
                            scores[length, key].append(
                                dict(
                                    cycle=(name, plan, r),
                                    old=error(old),
                                    new=error(new),
                                    fixed=abs(d["point"] - value),
                                    coverage=None
                                    if not band
                                    else (band[0] <= value <= band[1]),
                                    sparse=new["coverage"] < 0.25,
                                    models=[
                                        abs(x["point"] - value)
                                        for x in new["adaptive"]["models"][key]
                                    ],
                                )
                            )
    return scores


def show(scores, detail=False):
    for (length, key), rows in sorted(scores.items()):
        groups = defaultdict(list)
        resets = set()
        for row in rows:
            groups[row["cycle"]].append(row)
            resets.add(row["cycle"][-1])
        results = []
        for field in ("old", "new"):
            data = [r[field] for r in rows]
            balanced = mean(mean(x[field] for x in g) for g in groups.values())
            results.append(f"{mean(data):.3f} / {median(data):.3f} / {balanced:.3f}")
        hits = [r["coverage"] for r in rows if r["coverage"] is not None]
        print(
            f"{length} {key} n={len(rows)}, resets={len(resets)}, cycles={len(groups)}",
            " -> ".join(results),
            f"fixed={mean(x['fixed'] for x in rows):.3f}, coverage={sum(hits)}/{len(hits)}",
        )
        if detail:
            print(
                "single forecasts",
                *["%.2f" % mean(col) for col in zip(*(r["models"] for r in rows))],
            )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--home", type=Path)
    p.add_argument("--independent", action="store_true")
    p.add_argument("--detail", action="store_true")
    args = p.parse_args()
    if args.home:
        with (
            TemporaryDirectory() as d,
            closing(storage.Index([args.home], Path(d))) as idx,
        ):
            idx.scan()
            print("Local input counts", len(idx.files), len(idx.errors))
            scores = evaluate(list(idx.rate_rows()), idx.db)
    else:
        scores = evaluate(independent() if args.independent else synthetic())
    print("MAE / median AE / account-cycle balanced MAE. End errors are in hours.")
    show(scores, args.detail)
    if not args.home:
        # Guard the independent evaluation against disappearing observations and unit mixups.
        limits = {
            (300, "one"): 6,
            (300, "three"): 20,
            (300, "end"): 0.5,
            (10080, "end"): 9 if args.independent else 6,
        }
        for k, limit in limits.items():
            assert len(scores[k]) >= 40, k
            assert mean(x["new"] for x in scores[k]) <= limit, k
