"""Personal quota forecasts. Inputs are percentages, not token counts or account balances."""

from collections import defaultdict
from datetime import datetime
from statistics import median
import pace
from pace import HOUR

DAY = HOUR * 24


def clock(t):
    d = datetime.fromtimestamp(t / 1000)
    return int(d.weekday() >= 5), d.hour


def segments(a, b, start, short):
    """Split at window-relative or wall-clock hour boundaries, including partial bins."""
    while a < b:
        d = datetime.fromtimestamp(a / 1000)
        hour = (a - start) // HOUR if short else d.hour
        edge = (
            start + (hour + 1) * HOUR
            if short
            else a - (d.minute * 60 + d.second) * 1000 - a % 1000 + HOUR
        )
        edge = min(edge, b)
        yield int(d.weekday() >= 5), int(hour), (edge - a) / HOUR
        a = edge


def bins(series, start, short):
    """Keep exposure as well as consumption. Gaps and clipping cannot teach pace."""
    entries = defaultdict(lambda: [0, 0])
    for (a, u), (b, v) in zip(series, series[1:]):
        if not 0 < b - a <= HOUR * 0.75 or v >= 100:
            continue
        rate = (v - u) * HOUR / (b - a)
        for group, h, span in segments(a, b, start, short):
            row = entries[group, h]
            row[0] += span
            row[1] += span * rate
    return {k: (t, max(0, x)) for k, (t, x) in entries.items() if t >= 1 / 6 - 1e-6}


def fit(history):
    """Alternate between individual cycle intensity and hourly shares.
    Normalising incomplete cycles by their own duration would bias late hours.
    """
    curve = {}
    intensity = []
    for _ in range(4):
        cells = defaultdict(list)
        intensity = []
        for row in history:
            observed = sum(x for t, x in row.values())
            expected = sum(t * curve.get(k, 1) for k, (t, x) in row.items())
            if expected <= 0 or observed <= 0:
                continue
            scale = observed / expected
            intensity.append(scale)
            for (g, h), (t, x) in row.items():
                for k in [(g, h), (2, h)]:
                    cells[k].append((x / scale, t))

        def rate(k):
            return sum(x for x, _ in cells[k]) / sum(t for _, t in cells[k])

        # Shrink a poorly sampled day type toward the local all-days curve.
        curve = {}
        for g, h in list(cells):
            if g == 2:
                continue
            common = rate((2, h))
            mass = sum(t for _, t in cells[g, h])
            curve[g, h] = max(0.01, (rate((g, h)) * mass + common * 6) / (mass + 6))
            curve.setdefault((1 - g, h), max(0.01, common))
    return curve, median(intensity) if intensity else 0


class Profile:
    def __init__(self, minutes, previous):
        self.minutes = minutes
        self.short = minutes <= 1440
        self.previous = previous[-48:]
        self.rows = [bins(s, r - minutes * 60000, self.short) for r, s in self.previous]
        self.rows = [
            x
            for x in self.rows
            if len(x) >= 2
            and (self.short or sum(t for t, _ in x.values()) >= min(24, minutes / 120))
        ]
        self.curve, self.scale = fit(self.rows)

    def apply(self, w, series):
        now, used = series[-1]
        begin = series[0][0]
        reset = w["reset"]
        start = reset - self.minutes * 60000
        coverage = min(1, w["active"] / max(0.001, w["elapsed"]))
        w.update(weight=0, coverage=round(coverage, 3), curve=[], projection=None)
        if not w["slope"] or used >= 100:
            return w
        hours = (reset - now) / HOUR
        w["projection"] = used + hours * w["slope"]
        # A few clusters of log entries cannot account for a whole week.
        if self.minutes > 31 * 1440 or (not self.short and coverage < 0.25):
            return w
        curve, scale = self.curve, self.scale
        n = len(self.rows)
        if not self.short and w["elapsed"] >= 24 and n < 3:
            partial = bins(series, start, False)
            if len(partial) >= 12:
                curve, scale = fit([*self.rows, partial])
                n += 1
        if not curve:
            return w
        total = sum(curve.values()) / len(curve)

        def span(a, b):
            for g, h, d in segments(a, b, start, self.short):
                yield d, curve.get((g, h), total)

        mass = sum(d * r for d, r in span(begin, now))
        if mass < 1e-6:
            return w
        weight = (
            min(1, coverage * 1.6)
            * min(1, n / (4 if self.short else 1))
            * min(1, len(curve) / ((self.minutes / 60 if self.short else 24) * 1.5))
        )
        # Regularize brief or very quiet starts toward past typical intensity.
        observed = w["delta"]
        prior = scale * mass
        strength = min(1, observed / (observed + 2.5))
        amplitude = (observed * strength + prior * (1 - strength)) / mass
        if not weight or not amplitude:
            return w
        w["weight"] = round(weight, 3)
        timeline = [(0, 0)]
        for d, r in span(now, reset):
            duration, spent = timeline[-1]
            timeline.append((duration + d, spent + d * r * amplitude))

        def ahead(h):
            h = min(h, hours)
            for (a, u), (b, v) in zip(timeline, timeline[1:]):
                if b >= h:
                    return (u + (v - u) * (h - a) / (b - a)) / h
            return timeline[-1][1] / h

        def blend(x, y):
            return x * (1 - weight) + y * weight

        w["short"] = blend(w["short"], ahead(1))
        w["three"] = blend(w["three"], ahead(3))
        values = [(d, blend(d * w["slope"], x)) for d, x in timeline]
        cost = values[-1][1]
        w["projection"] = used + cost
        remain = 100 - used
        duration = hours * remain / max(cost, 1e-6)
        for (a, x), (b, y) in zip(values, values[1:]):
            if y >= remain and y > x:
                duration = a + (remain - x) * (b - a) / (y - x)
                break
        duration = max(0.000001, min(24 * 3650, duration))
        w["slope"] = remain / duration
        w["end"] = now + round(duration * HOUR)
        w["bounds"] = [now + round(duration * HOUR / f) for f in (1.3, 0.7)]
        w["curve"] = [[now + round(d * HOUR), used + x] for d, x in values]
        return w


def analyze(series, minutes, reset, previous=(), profile=None):
    w = pace.analyze(series, minutes, reset, previous)
    safe = [
        (r, s)
        for r, s in previous
        if r <= series[-1][0] and len(s) > 1 and s[-1][0] <= r
    ]
    if profile is None or profile.minutes != minutes or profile.previous != safe[-48:]:
        profile = Profile(minutes, safe)
    return profile.apply(w, series)
