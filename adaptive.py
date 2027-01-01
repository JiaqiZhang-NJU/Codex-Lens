"""Causal, cycle-balanced quota forecasts. All times are milliseconds."""

from bisect import bisect_left, bisect_right
from collections import defaultdict
from datetime import datetime
from math import ceil, exp, log
from statistics import mean, median

import forecasting
import pace
import validation

H = pace.HOUR
STEP = ("one", "three", "end")
MODELS = ("profile", "recent", "cycle", "clock", "peers", "activity", "sparse")
CHECKS = (0.2, 0.4, 0.6, 0.8)


class Signals:
    """Observed local calls only. A change without local activity is not attributed to another device."""

    def __init__(self, calls=()):
        self.calls = sorted(calls, key=lambda c: c[0])
        self.times = [r[0] for r in self.calls]

    def at(self, series, coverage):
        t, used = series[-1]
        i = bisect_right(self.times, t - H / 2)
        recent = self.calls[i : bisect_right(self.times, t)]
        buckets = defaultdict(set)
        for ts, sid, kind in recent:
            if kind == "agent":
                buckets[int((t - ts) // 300000)].add(sid)
        agents = max(map(len, buckets.values()), default=0)
        n = len(recent)
        span = (t - series[0][0]) / H
        active = len({(t - a) // 300000 for a, *_ in recent})
        level = pace.period_rate(series, 0.5)
        if agents >= 2:
            mode = "parallel"
        elif n >= 12 and active >= 4 and span >= 3 and coverage >= 0.6:
            mode = "long"
        elif n >= 6 and active >= 3:
            mode = "steady"
        elif (not n and level and level > 0) or coverage < 0.2:
            mode = "missing"
        elif n < 4 and (datetime.fromtimestamp(t / 1000).hour < 6 or level == 0):
            mode = "quiet"
        else:
            mode = "brief"
        return dict(mode=mode, calls=n, agents=agents, bins=active)


def from_db(db, account, cutoff):
    return Signals(
        db.execute(
            """SELECT c.t,c.sid,s.kind FROM calls c JOIN threads s USING(sid)
        WHERE c.t>=? AND c.hidden=0 AND c.account=? AND c.provider IN ('','openai')
          AND c.billing<>'api' AND s.kind<>'review' AND c.model GLOB 'gpt-*'
        ORDER BY c.t DESC LIMIT 100000""",
            (cutoff - H, account),
        )
    )


def distinct(past, now):
    """Keep one coherent span per reset. Never splice fragments across top-ups or plans."""
    unique = []
    for r, s in sorted(past, key=lambda x: x[0]):
        if r > now or len(s) < 2 or s[-1][0] > r or s[0][0] >= s[-1][0]:
            continue
        if unique and r - unique[-1][0] <= pace.TOLERANCE:
            if s[-1][0] - s[0][0] > unique[-1][1][-1][0] - unique[-1][1][0][0]:
                unique[-1] = (r, s)
        else:
            unique.append((r, s))
    independent = []
    for r, s in reversed(unique):
        if not independent or r <= independent[-1][1][0][0]:
            independent.append((r, s))
            if len(independent) == 48:
                break
    return independent[::-1]


def levels(rows, reset, t):
    """Outcome visibility is limited to a ten-minute late observation in the same cycle."""
    actual = {}
    for h, k in [(1, "one"), (3, "three")]:
        target = t + h * H
        if target <= reset:
            j = bisect_left(rows, [target])
            if j < len(rows) and rows[j][0] - target <= H / 6 and rows[j][0] <= reset:
                actual[k] = rows[j]
    return actual


def normalize(items):
    total = sum(items.values())
    return {k: v / total for k, v in items.items()}


def quantile(a, q):
    return sorted(a)[min(len(a) - 1, max(0, ceil((len(a) + 1) * q) - 1))]


def mid(a):
    return round(median(a), 3) if a else None


def avg(a):
    return round(mean(a), 3) if a else None


def measure(errors):
    return dict(n=len(errors), error=avg(errors), median=mid(errors))


def clipped(k, rate, now, used, reset):
    if k == "end":
        return min((reset - now) / H, (100 - used) / max(1e-6, rate))
    return min(100, used + (1 if k == "one" else 3) * rate)


def sparse_estimate(w, series, hours):
    """Treat a reported balance as evidence even if no call was recorded in a long gap."""
    t, u = series[-1]
    span = w["elapsed"]
    position = hours - (w["reset"] - t) / H
    elapsed_mean = w["average"]
    since_start = u / position if position >= 0.25 else elapsed_mean
    # A partial start with non-zero balance constrains the rate. Long empty gaps are unknown.
    base = (
        elapsed_mean
        if position < span + 0.25
        else 0.65 * elapsed_mean + 0.35 * since_start
    )
    if hours <= 24:
        center = 100 / hours
        exposure = min(1, span / hours) * w["coverage"]
        return (0.7 - 0.45 * exposure) * center + (0.3 + 0.45 * exposure) * min(
            3 * center, base
        )
    # Geometrically pool the observed slope and the reset-to-now slope.
    # A delayed first sample can otherwise give the latest burst the weight of a whole week.
    if since_start > 0 and position - span >= 1:
        return (elapsed_mean * since_start) ** 0.5
    rates = [base]
    for h in (6, 12, 24, 48, 72):
        if span < h:
            continue
        i = bisect_right(series, [t - h * H, 101]) - 1
        if i >= 0 and series[i][0] < t:
            rates.append((u - series[i][1]) * H / (t - series[i][0]))
    return max(1e-6, median(rates))


class Pool:
    """Train only after a cycle closes, so all predictions in the next one share a frozen history."""

    def __init__(self, minutes, signals=None):
        self.minutes = minutes
        self.hours = minutes / 60
        self.signals = signals or Signals()
        self.cycles = []
        self.errors = {k: defaultdict(list) for k in STEP}
        self.scores = {k: [] for k in STEP}
        self.cases = [[] for _ in CHECKS]
        self.brier = []
        self.samples = defaultdict(list)
        self.attempts = defaultdict(int)

    def rates(self, w, series, activity):
        t, u = series[-1]
        cycle = w["average"]
        recent = next(
            (r for r in (pace.period_rate(series, 0.5), *w["recent"]) if r is not None),
            cycle,
        )
        default = 100 / self.hours
        sparse = sparse_estimate(w, series, self.hours)
        # Use historical increases over the same horizon, at most one vote per prior cycle.
        result = {}
        features = {}
        for k, old in zip(STEP, ("short", "three", "slope")):
            speed = w[old]
            peers = self.samples[k]
            phase = 1 - (w["reset"] - t) / (self.hours * H)
            categories = []
            similar = []
            for cases in peers[-32:]:
                distance, value, mode = min(
                    (
                        (abs(p - phase) + 0.15 * abs(a - u) / 100, rate, mode)
                        for p, a, rate, mode in cases
                    ),
                    key=lambda row: row[0],
                )
                if distance < 0.43:
                    categories.append(value)
                    if mode == activity["mode"]:
                        similar.append(value)
            # For the time-to-exhaustion scenario, active sessions tend to finish
            # sooner. Only use the faster fallback for an observed burst or an
            # already above-budget window. Otherwise preserve neutral pacing.
            fast = k == "end" and (
                w["average"] > default
                or u >= 100 * phase
                or activity["mode"] in ("parallel", "steady")
            )
            center = default * (1.75 if fast else 1)
            peer = (
                median(categories)
                if len(categories) >= 3
                else center
                if self.hours <= 24
                else sparse
            )
            if len(similar) >= 3:
                activity_rate = median(similar)
            else:
                activity_rate = (
                    peer
                    * {
                        "parallel": 1.25,
                        "steady": 1.08,
                        "long": 1.05,
                        "quiet": 0.6,
                        "missing": 1,
                        "brief": 0.9,
                    }[activity["mode"]]
                )
            clock = w["habit"] if w["days"] >= 2 else None
            clock = clock if clock is not None and k == "one" else speed
            results = dict(
                profile=speed,
                recent=recent,
                cycle=cycle,
                clock=clock,
                peers=peer,
                activity=activity_rate,
                sparse=sparse,
            )
            result[k] = results
            features[k] = dict(peers=len(categories), similar=len(similar))
        return result, features

    def combine(self, k, w, features):
        history = self.errors[k]
        n = len(history.get("profile", []))
        if w["count"] <= 3 and not n:
            return {m: float(m == "profile") for m in MODELS}
        # With regular dense sampling the existing clock profile has enough exposure.
        # Only displace it when a challenger has lower error across independent cycles.
        short = self.hours <= 24
        regular = w["coverage"] >= 0.5 and (
            not short or w["average"] <= 200 / self.hours
        )
        if regular or (
            not bisect_right(self.signals.times, w["series"][-1][0])
            and w["coverage"] >= 0.35
        ):
            prior_errors = history.get("profile", [])
            best = min((mean(a) for a in history.values() if a), default=0)
            if n < 12 or not best or mean(prior_errors) <= best * 1.35:
                return {m: float(m == "profile") for m in MODELS}
        full = (
            w["coverage"] > 0.8
            and w["weight"] > 0.45
            and w["average"] < 200 / self.hours
        )
        # Relative prior strengths. Dense traces normally take the guard above.
        # Sparse short horizons regress toward typical spend. Long-window
        # depletion relies chiefly on the reset-to-now and observed slopes.
        if short:
            burst = (
                w["coverage"] < 0.35
                or w["elapsed"] < 0.6
                or w["average"] > 200 / self.hours
            )
            first = 1.25 if burst else 10 if full else 2.5
            prior = dict(
                zip(
                    MODELS,
                    {
                        "one": (first, 0.3, 0.3, 0.6, 3, 2, 5),
                        "three": (1 if full else 0.6, 0.1, 0.15, 0, 7, 5, 0.35),
                        "end": (1.5, 0.1, 0.4, 0, 5, 3, 0.6)
                        if full
                        else (0.8, 0.1, 0.2, 0, 8, 5, 0.35),
                    }[k],
                )
            )
        else:
            prior = dict(
                zip(
                    MODELS,
                    {
                        "one": (4, 3, 0.5, 1, 0.3, 0.3, 0.2),
                        "three": (4, 1, 0.5, 0, 0.3, 0.3, 0.2),
                        "end": (0.5, 0.02, 0.8, 0, 0.2, 0.2, 5),
                    }[k],
                )
            )
            if features["peers"] < 3:
                prior["peers"] = prior["activity"] = 0
        if w["days"] < 2:
            prior["clock"] = 0
        learned = {}
        scale = (
            self.hours / 8
            if k == "end"
            else max(0.25, 100 / self.hours * (1 if k == "one" else 3))
        )
        for m in MODELS:
            values = history.get(m, [])[-32:]
            error = mean(values) if values else scale
            learned[m] = error
        best = min(learned.values())
        strength = min(1, n / 8)
        temperature = max(best * 0.55, 0.08 * scale, 1e-5)
        return normalize(
            {
                m: p * exp(-min(10, (learned[m] - best) / temperature) * strength)
                for m, p in prior.items()
            }
        )

    def predict(self, w, series, details=True):
        t, u = series[-1]
        r = w["reset"]
        activity = self.signals.at(series, w["coverage"])
        a = w["adaptive"] = {
            "activity": activity,
            "models": {},
            "intervals": {},
            "cycles": len(self.cycles),
        }
        if not w["slope"] or u >= 100:
            if details:
                self.describe(w)
            return w
        rates, features = self.rates(w, series, activity)
        phase = 1 - (r - t) / (self.hours * H)
        for k in STEP:
            models = rates[k]
            weights = self.combine(k, w, features[k])
            values = {m: clipped(k, v, t, u, r) for m, v in models.items()}
            if k == "end":
                # Pool durations before converting back to a rate. One burst must not dominate a week.
                if weights["profile"] == 1:
                    rate = w["slope"]
                    a["personal"] = w["weight"]
                else:
                    hours = (r - t) / H
                    # Temper isolated near-zero and burst rates on the multiplicative time scale.
                    floor = 100 / self.hours / 4
                    ceiling = 100 / self.hours * 4 if self.hours <= 24 else 100
                    rate = exp(
                        sum(
                            weights[m] * log(min(ceiling, max(floor, v)))
                            for m, v in models.items()
                        )
                    )
                    duration = max(1 / 3600, (100 - u) / rate)
                    rate = (100 - u) / duration
                    w["slope"] = rate
                    w["end"] = t + round(duration * H)
                    w["projection"] = u + rate * hours
                    w["curve"] = []
                    a["personal"] = round(
                        weights["profile"] * w["weight"]
                        + weights["clock"]
                        + (
                            weights["peers"] + weights["activity"]
                            if features[k]["peers"] >= 3
                            else 0
                        ),
                        3,
                    )
                    w["weight"] = a["personal"]
            else:
                rate = sum(weights[m] * v for m, v in models.items())
                w["short" if k == "one" else "three"] = rate
            point = clipped(k, rate, t, u, r)
            residuals = []
            for cycle in self.scores[k]:
                near = min(cycle, key=lambda row: abs(row["phase"] - phase))
                residuals.append(near["abs"])
            band = None
            if len(residuals) >= 8:
                radius = quantile(residuals, 0.8)
                band = [
                    max(0 if k == "end" else u, point - radius),
                    min((r - t) / H if k == "end" else 100, point + radius),
                ]
            a["intervals"][k] = dict(point=point, band=band, n=len(residuals))
            a["models"][k] = [
                dict(
                    model=m,
                    weight=round(weights[m], 4),
                    point=values[m],
                    error=avg(self.errors[k].get(m, [])),
                    cycles=len(self.errors[k].get(m, [])),
                )
                for m in MODELS
            ]
        # Keep the short horizons monotone when the longer-horizon model expects less activity.
        if t + 3 * H <= r and w["three"] * 3 < w["short"]:
            w["three"] = w["short"] / 3
            d = a["intervals"]["three"]
            d["point"] = a["intervals"]["one"]["point"]
            if d["band"]:
                d["band"][1] = max(d["band"][1], d["point"])
        if details:
            self.describe(w)
        return w

    def describe(self, w):
        a = w["adaptive"]
        a["replay"] = {}
        for k, groups in self.scores.items():
            rows = [row for group in groups for row in group]
            hits = [row["hit"] for row in rows if row["hit"] is not None]
            a["replay"][k] = dict(
                **measure([x["abs"] for x in rows]),
                cycles=len(groups),
                covered=sum(hits),
                bands=len(hits),
                total=self.attempts[k],
                values=[
                    [x["target"], round(x["predicted"], 2), x["actual"]]
                    for x in rows[-16:]
                ],
            )
        phase = 1 - (w["reset"] - w["series"][-1][0]) / (self.hours * H)
        ix = min(range(4), key=lambda i: abs(CHECKS[i] - phase))
        cases = self.cases[ix]
        risk, n = (
            validation.probability(cases, w["projection"])
            if w["projection"] is not None and abs(CHECKS[ix] - phase) <= 0.15
            else (None, 0)
        )
        w["validation"] = dict(
            **a["replay"],
            cycles=len(self.cycles),
            step=round(CHECKS[ix] * 100),
            confirmed=len(cases),
            hits=sum(x > 100 and y for x, y in cases),
            missed=sum(x <= 100 and y for x, y in cases),
            false=sum(x > 100 and not y for x, y in cases),
            brier=avg(self.brier),
            scored=len(self.brier),
            probability=round(risk * 100, 1) if risk is not None else None,
            peers=n,
        )

    def finish(self, r, series):
        """Score a closed cycle at bounded landmarks, never learning from an incomplete outcome."""
        result = validation.outcome(series, r)
        hit = next((t for t, u in series if u >= 100), None)
        profile = forecasting.Profile(self.minutes, self.cycles)
        samples = defaultdict(list)
        losses = defaultdict(lambda: defaultdict(list))
        scores = defaultdict(list)
        seen = set()
        # Include early short-window samples so that three-hour targets can still be observed.
        for f in (0.08, *CHECKS):
            target = r - (1 - f) * self.hours * H
            i = max(2, bisect_left(series, [target]))
            if i >= len(series) or i in seen or series[i][1] >= 100:
                continue
            t, u = series[i]
            if t - target > min(self.hours * 0.14, 5) * H:
                continue
            seen.add(i)
            prefix = series[: i + 1]
            w = forecasting.analyze(prefix, self.minutes, r, self.cycles, profile)
            if not w["slope"]:
                continue
            w = self.predict(w, prefix, False)
            if f in CHECKS and result is not None:
                cases = self.cases[CHECKS.index(f)]
                risk, _ = validation.probability(cases, w["projection"])
                if risk is not None:
                    self.brier.append((risk - result) ** 2)
                cases.append((w["projection"], result))
            phase = 1 - (r - t) / (self.hours * H)
            measured = levels(series, r, t)
            for h, k in [(1, "one"), (3, "three")]:
                if r >= t + h * H:
                    self.attempts[k] += 1
            self.attempts["end"] += 1
            if hit and hit < r and hit >= t + H / 2:
                measured["end"] = (hit, (hit - t) / H)
            for k, (ts, actual) in measured.items():
                a = w["adaptive"]
                d = a["intervals"][k]
                band = d["band"]
                for m in a["models"][k]:
                    losses[k][m["model"]].append(abs(m["point"] - actual))
                scores[k].append(
                    dict(
                        phase=phase,
                        target=ts,
                        abs=abs(actual - d["point"]),
                        hit=(band[0] <= actual <= band[1]) if band else None,
                        predicted=d["point"],
                        actual=actual,
                    )
                )
                change = (100 - u) if k == "end" else max(0, actual - u)
                samples[k].append(
                    (phase, u, change * H / (ts - t), a["activity"]["mode"])
                )
        for k, values in samples.items():
            if not values:
                continue
            self.samples[k].append(values)
            self.scores[k].append(scores[k])
            for m in MODELS:
                self.errors[k][m].append(mean(losses[k][m]))
        self.cycles.append((r, series))
        self.cycles = self.cycles[-48:]


def fit(minutes, past, signals=None):
    model = Pool(minutes, signals)
    for r, s in past:
        model.finish(r, s)
    return model
