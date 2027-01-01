"""Usage reference prices in USD / 1M. Fixed snapshot, never fetch over the network."""

from __future__ import annotations
import math
import policy
import re
import pace
import forecasting
import adaptive
import validation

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
    budgets = d.get("budgets", {})
    if not isinstance(budgets, dict) or len(budgets) > 300:
        raise ValueError()
    for k, b in budgets.items():
        if (
            not re.fullmatch(r"(anonymous|[0-9a-f]{12})/[0-9]{1,6}", k)
            or not 0 < value(b) <= 100
        ):
            raise ValueError()
    thresholds = d.get("thresholds", [30, 20, 10, 5])
    if (
        not isinstance(thresholds, list)
        or len(thresholds) > 12
        or any(not 0 < value(x) <= 100 for x in thresholds)
    ):
        raise ValueError()
    burst = value(d.get("burst", 10))
    if burst > 100:
        raise ValueError()
    quiet = d.get("quiet", ["23:00", "08:00"])
    if (
        not isinstance(quiet, list)
        or len(quiet) != 2
        or any(
            not isinstance(t, str) or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", t)
            for t in quiet
        )
    ):
        raise ValueError()
    return {
        **policy.validate(d),
        "background": bool(d.get("background", False)),
        "budgets": budgets,
        "thresholds": sorted(set(thresholds), reverse=True),
        "quiet": quiet,
        "burst": burst,
        "early": bool(d.get("early", True)),
        "notify": bool(d.get("notify", False)),
        "alerts": bool(d.get("alerts", True)),
        "rates": rates,
        "monthly": value(d.get("monthly", 0)),
        "theme": "dark" if d.get("theme") == "dark" else "light",
        "speed": bool(d.get("speed", False)),
        "write12": bool(d.get("write12", False)),
        "hideNames": bool(d.get("hideNames", False) or d.get("privateMode", False)),
    }


def observed(sessions, first, now, account):
    if callable(sessions):
        return sessions(first, now, account)
    return sum(
        c[4] + c[7]
        for s in sessions
        if s["kind"] != "review"
        for c in s["calls"]
        if (c[11] if len(c) > 11 else s["provider"]) in ("openai", "")
        and (c[12] if len(c) > 12 else s.get("_account", "")) == account
        and (len(c) <= 13 or c[13] != "api")
        if first < c[0] <= now and c[1].startswith("gpt-")
    )


def forecast(samples, sessions, signals=None):
    if not samples:
        return None
    samples = sorted(samples, key=lambda r: r[0])
    now, plan, windows, account = samples[-1]
    report = {"time": now, "plan": plan, "account": account, "windows": []}
    groups = pace.cycles([r for r in samples if r[3] == account])
    current = {}
    for ts, tier, entries, owner in reversed(samples):
        if owner != account:
            continue
        if tier != plan:
            break
        for minutes, reset, used in entries:
            if minutes not in current and (ts == now or reset > now):
                current[minutes] = (ts, reset, used)
        if len(current) >= len(groups) and groups.keys() <= current.keys():
            break
    for minutes, (observed_at, reset, used) in current.items():
        items = groups.get(minutes)
        if not items or items[-1][1][-1][0] != observed_at or items[-1][0] != reset:
            if 0 < minutes <= 525600 and 0 < reset < 8640000000000000:
                win = pace.analyze([[observed_at, used]], minutes, reset)
                win["time"] = observed_at
                win["invalid"] = True
                report["windows"].append(win)
            continue
        series = items[-1][1]
        past = adaptive.distinct(items[:-1], observed_at)
        win = forecasting.analyze(series, minutes, reset, past)
        if minutes in (300, 10080):
            pool = adaptive.fit(minutes, past, signals)
            pool.predict(win, series)
        validation.diagnostics(win, series, past)
        if "adaptive" in win and len(past) < 8 and win["confidence"] != "暂无":
            win["confidence"] = "有限"
        win["time"] = observed_at
        if win["slope"]:
            seen = observed(sessions, series[0][0], observed_at, account)
            if seen:
                win["tokens"] = round(seen * (100 - used) / win["delta"])
        report["windows"].append(win)
    return report if report["windows"] else None


def accounts(samples, sessions):
    groups = {}
    for row in samples:
        groups.setdefault(row[3], []).append(row)
    return sorted(
        [q for rows in groups.values() if (q := forecast(rows, sessions))],
        key=lambda q: -q["time"],
    )
