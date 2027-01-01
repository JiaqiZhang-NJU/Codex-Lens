"""Local predictions as issued. A historical replay can never create journal entries."""

from bisect import bisect_left
from statistics import mean
from adaptive import H, STEP, MODELS, levels, measure
from pace import TOLERANCE, cycles
from validation import outcome


def same(item, account, plan, window):
    return (
        item["account"] == account
        and item["plan"] == plan
        and item["minutes"] == window
    )


def observe(item, groups, now):
    # Require the exact starting observation. A top-up invalidates its old span.
    for reset, series in reversed(groups.get(item["minutes"], [])):
        if abs(reset - item["reset"]) > TOLERANCE:
            continue
        start = item["at"]
        i = bisect_left(series, [start])
        if not any(ts == start and u == item["used"] for ts, u in series[i : i + 8]):
            continue
        observed = item["observed"]
        for k, (t, actual) in levels(series, item["reset"], start).items():
            if item["created"] < t <= now and k in item["points"]:
                observed.setdefault(k, [t, actual])
        if "early" not in item:
            visible = series[: bisect_left(series, [now + 1])]
            if not visible:
                return
            early = outcome(visible, reset)
            if early is True or early is False and reset <= now:
                item["early"] = early
                if early:
                    t = next(t for t, v in visible if v >= 100)
                    if item["created"] < t:
                        observed["end"] = [t, (t - start) / H]
        return


def snapshot(q, w, now):
    t = w["time"]
    info = w.get("adaptive", {})
    if (
        not info.get("intervals")
        or not 0 <= now - t <= H / 4
        or min(w["end"], w["reset"]) <= now
    ):
        return None
    points = {}
    for k, d in info["intervals"].items():
        if k != "end" and t + (1 if k == "one" else 3) * H > w["reset"]:
            continue
        points[k] = dict(
            prediction=d["point"],
            band=d["band"],
            models={m["model"]: m["point"] for m in info["models"][k]},
        )
    return dict(
        v=1,
        at=t,
        created=now,
        account=q["account"],
        plan=q["plan"],
        minutes=w["minutes"],
        used=w["used"],
        reset=w["reset"],
        mode=info["activity"]["mode"],
        points=points,
        observed={},
        warning=w["end"] < w["reset"],
        probability=w["validation"]["probability"],
    )


def summarize(items):
    stats = {}
    models = {}
    for k in STEP:
        values = [
            (e["points"][k], e["observed"][k][1]) for e in items if k in e["observed"]
        ]
        errors = [abs(p["prediction"] - v) for p, v in values]
        bands = [p["band"][0] <= v <= p["band"][1] for p, v in values if p["band"]]
        stats[k] = dict(
            **measure(errors),
            covered=sum(bands),
            bands=len(bands),
            total=sum(k in e["points"] for e in items),
        )
        models[k] = [
            dict(
                model=m,
                **measure(
                    [abs(p["models"][m] - v) for p, v in values if m in p["models"]]
                ),
            )
            for m in MODELS
        ]
    confirmed = [e for e in items if "early" in e]
    brier = [
        (e["probability"] / 100 - e["early"]) ** 2
        for e in confirmed
        if e["probability"] is not None
    ]
    alerts = dict(
        n=len(confirmed),
        hits=sum(e["early"] and e["warning"] for e in confirmed),
        false=sum(not e["early"] and e["warning"] for e in confirmed),
        missed=sum(e["early"] and not e["warning"] for e in confirmed),
        scored=len(brier),
        brier=round(mean(brier), 3) if brier else None,
    )
    recent = []
    for e in items[-16:][::-1]:
        # Do not expose internal account or plan identifiers through this list.
        recent.append(
            dict(
                created=e["created"],
                at=e["at"],
                reset=e["reset"],
                mode=e["mode"],
                used=e["used"],
                predicted={k: x["prediction"] for k, x in e["points"].items()},
                actual=e["observed"],
                early=e.get("early"),
                warning=e["warning"],
            )
        )
    resets = []
    for r in sorted(e["reset"] for e in items):
        if not resets or r - resets[-1] > TOLERANCE:
            resets.append(r)
    return dict(
        stats=stats,
        models=models,
        alerts=alerts,
        n=len(items),
        cycles=len(resets),
        recent=recent,
    )


def update(entries, q, samples, now):
    owner = q["account"]
    plan = q["plan"]
    groups = cycles([s for s in samples if s[3] == owner and s[0] <= now])
    for w in q["windows"]:
        if w.get("invalid"):
            continue
        items = [item for item in entries if same(item, owner, plan, w["minutes"])]
        for item in items:
            if len(item["points"]) == len(item["observed"]) and "early" in item:
                continue
            if now - item["reset"] <= 7 * 24 * H:
                observe(item, groups, now)
        saved = snapshot(q, w, now)
        if saved and not any(
            abs(o["reset"] - saved["reset"]) <= TOLERANCE
            and saved["at"] - o["at"] < H / 2
            for o in items
        ):
            items.append(saved)
            entries.append(saved)
        w["journal"] = summarize(items)
    # Never keep an unbounded copy of the observation stream.
    entries[:] = [x for x in entries if now - x["created"] < 180 * 24 * H][-2048:]
