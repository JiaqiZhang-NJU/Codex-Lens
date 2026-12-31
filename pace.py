"""Quota estimates. Times are milliseconds, rates are percentage points per hour."""

from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta
from statistics import median

HOUR = 3600000
TOLERANCE = 120000


def cycles(rows):
    """One account, ordered by time. Never link two plans or distinct reset windows."""
    groups = {}
    plan = None
    for t, p, windows, account in rows:
        if p != plan:
            groups.clear()
            plan = p
        for length, reset, used in windows:
            if (
                not 0 < length <= 525600
                or not reset - length * 60000 - TOLERANCE <= t <= reset
            ):
                continue
            items = groups.setdefault(length, [])
            if not items or abs(reset - items[-1][0]) > TOLERANCE:
                items.append([reset, []])
            group = items[-1]
            series = group[1]
            if series and used < series[-1][1] - 1:
                # A top-up starts a new observation span, even inside the same reset.
                if t - series[-1][0] < 60000 and t != rows[-1][0]:
                    continue
                series.clear()
            group[0] = reset
            series.append([t, used])
    return groups


def period_rate(series, hours):
    end, used = series[-1]
    target = end - hours * HOUR
    i = bisect_right(series, [target, 101]) - 1
    if i < 0:
        return None
    t, u = series[i]
    # Do not invent a boundary usage across an unobserved gap.
    if target - t > min(0.5, hours * 0.25) * HOUR:
        return None
    return max(0, used - u) / ((end - t) / HOUR)


def daily(series):
    now, used = series[-1]
    d = datetime.fromtimestamp(now / 1000)
    midnight = int(
        d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp() * 1000
    )
    i = bisect_left(series, [midnight])
    # A sample just before midnight bounds the day. Otherwise give a lower bound.
    near = i > 0 and midnight - series[i - 1][0] <= HOUR / 4
    base = series[i - 1 if near else i]
    return {
        "spent": round(max(0, used - base[1]), 3),
        "from": base[0],
        "partial": not near and base[0] > midnight,
    }


def historical(series, previous):
    """Median consumption for the next hour at the same local time on prior days."""
    now = series[-1][0]
    d = datetime.fromtimestamp(now / 1000)
    values = []
    candidates = [series] + [s for reset, s in previous[-48:][::-1]]
    for offset in range(1, 29):
        target = int((d - timedelta(days=offset)).timestamp() * 1000)
        for past in candidates:
            if not past[0][0] <= target < past[-1][0]:
                continue
            i = bisect_right(past, [target, 101]) - 1
            j = bisect_left(past, [target + HOUR])
            if (
                j < len(past)
                and max(target - past[i][0], past[j][0] - target - HOUR) <= HOUR / 4
            ):
                values.append(
                    max(0, past[j][1] - past[i][1]) * HOUR / (past[j][0] - past[i][0])
                )
                break
    return (median(values) if values else None, len(values))


def analyze(series, minutes, reset, previous=()):
    now, used = series[-1]
    first, initial = series[0]
    delta = round(used - initial, 6)
    remain = 100 - used
    elapsed = (now - first) / HOUR
    active = (
        sum(b[0] - a[0] for a, b in zip(series, series[1:]) if b[0] - a[0] <= HOUR / 4)
        / HOUR
    )
    past = [(t, s) for t, s in previous if t <= now and len(s) >= 2]
    recent = [period_rate(series, h) for h in (1, 3, 24)]
    habit, days = historical(series, past)
    points = [series[0]]
    for row in series[1:]:
        if row[1] != points[-1][1]:
            points.append(row)
    if points[-1][0] != now:
        points.append(series[-1])
    win = dict(
        minutes=minutes,
        reset=reset,
        used=used,
        count=len(series),
        series=points,
        delta=delta,
        elapsed=elapsed,
        active=active,
        recent=recent,
        habit=habit,
        days=days,
        lastHour=round(max(0, used - series[bisect_left(series, [now - HOUR])][1]), 4),
        today=daily(series),
        history=[[t, s[-1][1], s[-1][0], len(s)] for t, s in past[-6:][::-1]],
        average=None,
        slope=None,
        end=None,
        tokens=None,
        bounds=None,
        short=None,
        three=None,
    )
    if (
        len(series) < 3
        or delta < 2
        or elapsed < (0.5 if minutes > 300 else 1 / 6)
        or now >= reset
    ):
        return win
    avg = delta / elapsed
    # Short horizon reacts to recent changes. Revert toward the cycle mean at distance.
    pairs = [(avg, 22)]
    if len(series) >= 4:
        pairs.extend((r, w) for r, w in zip(recent, (32, 24, 10)) if r is not None)
        if days >= 2:
            pairs.append((habit, 12))
    short = sum(r * w for r, w in pairs) / sum(w for r, w in pairs)
    day = recent[-1]
    # A long gap should not make one recent burst determine several days of use.
    reliability = min(1.0, active / (0.5 * elapsed))
    long_run = avg if day is None else avg + reliability * (day - avg) / 2
    three = long_run + reliability * (short - long_run) / 2
    # A busy last hour has little predictive value several days into the future.
    horizon = min((reset - now) / HOUR, remain / max(long_run, 0.00001))
    weight = min(1, 3 / max(1, horizon)) * reliability
    pace = weight * short + (1 - weight) * long_run
    spread = max(
        0.15 * pace, sum(w * abs(r - pace) for r, w in pairs) / sum(w for r, w in pairs)
    )

    def end(speed):
        return now + round(min(remain / speed, 24 * 3650) * HOUR)

    win.update(
        average=avg,
        slope=pace,
        short=short,
        three=three,
        end=end(pace),
        bounds=[end(pace + spread), end(max(0.1 * pace, pace - spread))],
    )
    return win
