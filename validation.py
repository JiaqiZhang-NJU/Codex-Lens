"""Walk-forward diagnostics for the quota page. Never use the current outcome."""

from bisect import bisect_left
from collections import defaultdict
from statistics import mean
from forecasting import Profile, analyze, clock
from pace import HOUR


def outcome(series, reset):
    # An unfinished recording cannot disprove a warning.
    hit = next((t for t, u in series if u >= 100), None)
    if hit is not None:
        return hit < reset
    return False if 0 <= reset - series[-1][0] <= HOUR / 6 else None


def band(level):
    return 0 if level < 85 else 1 if level < 115 else 2


def probability(cases, level):
    pool = [observed for predicted, observed in cases if band(predicted) == band(level)]
    enough = (
        len(cases) >= 12
        and len(pool) >= 8
        and 2 <= sum(b for _, b in cases) <= len(cases) - 2
    )
    return ((sum(pool) + 1) / (len(pool) + 2) if enough else None), len(pool)


def review(minutes, past, w):
    # One forecast per cycle at each milestone. No oversampling long sessions.
    checkpoints = [0.2, 0.4, 0.6, 0.8]
    duration = minutes * 60000
    cases = [[] for _ in checkpoints]
    points = {1: [], 3: []}
    attempts = {1: 0, 3: 0}
    brier = []
    for k in range(max(0, len(past) - 48), len(past)):
        reset, series = past[k]
        if len(series) < 3:
            continue
        profile = None
        result = outcome(series, reset)
        for ix, f in enumerate(checkpoints):
            target = reset - (1 - f) * duration
            i = bisect_left(series, [target])
            if i < 2 or i >= len(series) or series[i][1] >= 100:
                continue
            now, u = series[i]
            if now - target > min(0.1 * duration, 3 * HOUR):
                continue
            if profile is None:
                prev = [(r, s) for r, s in past[:k] if r <= target]
                profile = Profile(minutes, prev)
            p = analyze(series[: i + 1], minutes, reset, prev, profile)
            if not p["slope"]:
                continue
            if result is not None:
                risk, _ = probability(cases[ix], p["projection"])
                if risk is not None:
                    brier.append((risk - result) ** 2)
                cases[ix].append((p["projection"], result))
            for h in points:
                future = now + h * HOUR
                if future > reset:
                    continue
                attempts[h] += 1
                j = bisect_left(series, [future])
                if j >= len(series) or series[j][0] - future > HOUR / 6:
                    continue
                t, actual = series[j]
                guess = min(
                    100, u + (t - now) / HOUR * p["short" if h == 1 else "three"]
                )
                points[h].append([t, round(guess, 2), actual])
    phase = 1 - (w["reset"] - w["series"][-1][0]) / duration
    ix = min(range(len(checkpoints)), key=lambda i: abs(checkpoints[i] - phase))
    runs = cases[ix]
    risk, n = (
        probability(runs, w["projection"])
        if w["projection"] is not None and abs(phase - checkpoints[ix]) <= 0.15
        else (None, 0)
    )

    def summary(h):
        values = points[h]
        return dict(
            n=len(values),
            total=attempts[h],
            error=round(mean(abs(p - u) for _, p, u in values), 3) if values else None,
            values=values[-16:],
        )

    return dict(
        one=summary(1),
        three=summary(3),
        cycles=min(len(past), 48),
        step=round(checkpoints[ix] * 100),
        confirmed=len(runs),
        hits=sum(p > 100 and y for p, y in runs),
        missed=sum(p <= 100 and y for p, y in runs),
        false=sum(p > 100 and not y for p, y in runs),
        brier=round(mean(brier), 3) if brier else None,
        scored=len(brier),
        probability=round(risk * 100, 1) if risk is not None else None,
        peers=n,
    )


def habits(series, past):
    # Split the samples by local time. No claims about the contents of a task.
    cells = defaultdict(lambda: [0, 0])
    for _, rows in [*past[-48:], (0, series)]:
        for (a, u), (b, v) in zip(rows, rows[1:]):
            if 0 < b - a <= HOUR / 4:
                g, h = clock((a + b) // 2)
                cell = cells[g, h]
                cell[0] += (b - a) / HOUR
                cell[1] += v - u
    return [
        [
            round(max(0, cells[g, h][1]) / cells[g, h][0], 2)
            if cells[g, h][0] >= 0.25 - 1e-6
            else None
            for h in range(24)
        ]
        for g in [0, 1]
    ]


def diagnostics(w, series, previous):
    now, used = series[-1]
    past = [(r, s) for r, s in previous if r <= now and len(s) >= 2 and s[-1][0] <= r]
    w["validation"] = report = w.get("validation") or review(w["minutes"], past, w)
    w["hours"] = habits(series, past)
    w["mode"] = "待观察"
    w["confidence"] = "暂无"
    w["scenarios"] = []
    if not w["slope"] or used >= 100:
        return w
    if w["coverage"] < 0.35:
        w["mode"] = "零散使用或缺测"
    elif w["active"] >= 3 and w["coverage"] >= 0.75:
        w["mode"] = "长时连续活动"
    elif w["recent"][0] is not None and w["recent"][0] > 1.5 * w["average"]:
        w["mode"] = "近期集中消耗"
    else:
        w["mode"] = "连续使用"
    s = report["one"]
    if (
        s["n"] >= 24
        and w["coverage"] >= 0.75
        and s["error"] <= 5
        and s["n"] >= 0.7 * s["total"]
    ):
        w["confidence"] = "较高"
    elif s["n"] >= 6 and w["coverage"] >= 0.35 and s["error"] <= 12:
        w["confidence"] = "中等"
    else:
        w["confidence"] = "有限"
    # All scenarios scale the same future curve and share the same reset.
    for ratio in (0.7, 1, 1.3):
        timeline = w["curve"] or [[now, used], [w["reset"], w["projection"]]]
        stop = None
        for (a, x), (b, y) in zip(timeline, timeline[1:]):
            if y > x and used + (y - used) * ratio >= 100:
                stop = round(
                    a + ((100 - used) / ratio - (x - used)) * (b - a) / (y - x)
                )
                break
        left = round(max(0, 100 - used - (w["projection"] - used) * ratio), 2)
        w["scenarios"].append(dict(scale=ratio, left=left, end=stop))
    w["bounds"] = [w["scenarios"][i]["end"] or w["reset"] for i in [2, 0]]
    if w["curve"]:
        w["curve"] = [[t, round(lvl, 3)] for t, lvl in w["curve"] if t < w["end"]]
        if w["end"] <= w["reset"]:
            w["curve"].append([w["end"], 100])
    return w
