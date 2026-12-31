"""Usage reference prices in USD / 1M. Fixed snapshot, never fetch over the network."""

from __future__ import annotations
import math

# Input excluding reads/writes, cache read, output. Source links in README.
RATES = {
    "gpt-6.3-astra": [8, 0.4, 40],
    "gpt-6.2-astra": [8, 0.4, 40],
    "gpt-6.2-sol": [2, 0.10, 10],
    "gpt-6.1-sol": [2, 0.10, 10],
    "gpt-6.1-terra": [1, 0.05, 5],
    "gpt-6-astra": [10, 1, 50],
    "gpt-6-sol": [2, 0.2, 10],
    "gpt-6-luna": [0.10, 0.01, 0.50],
    "gpt-5.6-sol": [5, 0.5, 30],
    "gpt-5.6-terra": [2, 0.2, 12],
    "gpt-5.6-luna": [0.2, 0.02, 1.2],
    "deepseek-v4-flash": [0.15, 0.003, 0.6],
    "deepseek-flash": [0.15, 0.003, 0.6],
    "deepseek-v4-pro": [0.66, 0.022, 1.98],
}


def settings(d):
    if not isinstance(d, dict):
        raise ValueError()
    rates = d.get("rates", {})
    if not isinstance(rates, dict) or len(rates) > 300:
        raise ValueError()

    def value(x):
        if type(x) not in (float, int) or not math.isfinite(x) or not 0 <= x <= 1e6:
            raise ValueError()
        return x

    for k, row in rates.items():
        if (
            not isinstance(k, str)
            or len(k) > 200
            or not isinstance(row, list)
            or len(row) != 3
        ):
            raise ValueError()
        for v in row:
            value(v)
    return {
        "rates": rates,
        "monthly": value(d.get("monthly", 0)),
        "theme": "dark" if d.get("theme") == "dark" else "light",
        "speed": bool(d.get("speed", False)),
        "write12": bool(d.get("write12", False)),
        "hideNames": bool(d.get("hideNames", False)),
    }


def forecast(samples, sessions):
    """Estimate from whole elapsed time since first compatible observation in a reset cycle.
    No extrapolation across cycle boundaries, anonymous accounts, plan changes or top-ups.
    """
    if not samples:
        return None
    samples = sorted(samples, key=lambda r: r[0])
    now, plan, windows, account = samples[-1]
    report = {"time": now, "plan": plan, "account": account, "windows": []}
    for minutes, reset, used in windows:
        start = reset - minutes * 60000
        series = []
        for ts, p, ws, who in samples:
            if p != plan or who != account or ts < start - 120000 or ts > reset:
                continue
            for length, r, u in ws:
                if minutes == length and abs(r - reset) <= 120000:
                    if series and u < series[-1][1] - 1:
                        # Ignore a brief lagging report from a concurrent request.
                        if ts - series[-1][0] < 60000 and ts != now:
                            continue
                        series.clear()
                    series.append([ts, u])
                    break
        if not series:
            series = [[now, used]]
        first, initial = series[0]
        remain = max(0, 100 - used)
        elapsed = (now - first) / 3600000
        delta = used - initial
        points = [series[0]]
        for row in series[1:]:
            if row[1] != points[-1][1]:
                points.append(row)
        if points[-1][0] != now:
            points.append([now, used])
        win = {
            "minutes": minutes,
            "used": used,
            "reset": reset,
            "count": len(series),
            "series": points,
            "delta": round(delta, 3),
            "slope": None,
            "end": None,
            "tokens": None,
        }
        if (
            len(series) >= 3
            and delta >= 2
            and elapsed >= (0.5 if minutes > 300 else 1 / 6)
        ):
            slope = delta / elapsed
            win["slope"] = slope
            win["end"] = now + round(remain / slope * 3600000)
            seen = sum(
                c[4] + c[7]
                for s in sessions
                if s["kind"] != "review"
                for c in s["calls"]
                if (c[11] if len(c) > 11 else s["provider"]) in ("openai", "")
                and (c[12] if len(c) > 12 else s.get("_account", "")) == account
                and (len(c) <= 13 or c[13] != "api")
                if first < c[0] <= now and c[1].startswith("gpt-")
            )
            if seen:
                win["tokens"] = round(seen * remain / delta)
        report["windows"].append(win)
    return report


def accounts(samples, sessions):
    groups = {}
    for row in samples:
        groups.setdefault(row[3], []).append(row)
    return sorted(
        [forecast(rows, sessions) for rows in groups.values()], key=lambda q: -q["time"]
    )
