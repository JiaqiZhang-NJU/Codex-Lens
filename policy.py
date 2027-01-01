"""Validated local preferences for retention, per-user labels and dated price changes."""

from datetime import date, datetime
import math
import re


def task_notes(data):
    """Keep names and explicit merges independent of the rebuildable index."""

    def valid(k):
        return isinstance(k, str) and re.fullmatch("[a-f0-9]{24}", k)

    def label(x, n):
        if not isinstance(x, str) or len(x) > n or any(ord(c) < 32 for c in x):
            raise ValueError("label")
        x.encode("utf8")
        return x.strip()

    if not isinstance(data, dict) or len(data) > 2000:
        raise ValueError("tasks")
    result = {}
    for k, meta in data.items():
        if (
            not valid(k)
            or not isinstance(meta, dict)
            or set(meta) - {"name", "tags", "into"}
        ):
            raise ValueError("task")
        into = meta.get("into", "")
        if into != "" and (not valid(into) or into == k):
            raise ValueError("merge")
        tags = meta.get("tags", [])
        if not isinstance(tags, list) or len(tags) > 8:
            raise ValueError("tags")
        name = label(meta.get("name", ""), 80)
        tags = list(dict.fromkeys(t for t in (label(x, 20) for x in tags) if t))
        if name or tags or into:
            result[k] = dict(name=name, tags=tags, into=into)
    if any(result.get(x["into"], {}).get("into") for x in result.values()):
        raise ValueError("nested merge")
    return result


def assignments(data):
    if not isinstance(data, dict) or len(data) > 5000:
        raise ValueError("assignments")
    for k, target in data.items():
        if (
            not isinstance(k, str)
            or not re.fullmatch("[0-9a-f]{24}", k)
            or not isinstance(target, str)
            or not re.fullmatch("own|unassigned|[0-9a-f]{24}", target)
        ):
            raise ValueError("assignment")
    return data


def spending(data):
    if not isinstance(data, dict) or set(data) - {"task", "project"}:
        raise ValueError("limits")
    out = {}
    for kind in ("task", "project"):
        goals = data.get(kind, {})
        if not isinstance(goals, dict) or len(goals) > 200:
            raise ValueError("limits")
        out[kind] = {}
        for k, value in goals.items():
            if (
                not isinstance(k, str)
                or not 0 < len(k) <= 1200
                or kind == "task"
                and not re.fullmatch("[a-f0-9]{24}", k)
            ):
                raise ValueError("target")
            if not isinstance(value, dict) or set(value) - {"tokens", "usd"}:
                raise ValueError("limit")
            tokens = value.get("tokens", 0)
            usd = value.get("usd", 0)
            if (
                type(tokens) is not int
                or not 0 <= tokens <= 9_000_000_000_000_000
                or type(usd) not in (float, int)
                or not math.isfinite(usd)
                or not 0 <= usd <= 1e9
                or not (tokens or usd)
            ):
                raise ValueError("amount")
            out[kind][k] = dict(tokens=tokens, usd=usd)
    return out


def validate(cfg):
    def option(key, choices, default):
        value = cfg.get(key, default)
        if type(value) is not type(default) or value not in choices:
            raise ValueError(key)
        return value

    def aliases(key, accounts=False):
        pairs = cfg.get(key, {})
        if not isinstance(pairs, dict) or len(pairs) > 500:
            raise ValueError(key)
        out = {}
        for k, v in pairs.items():
            if (
                not isinstance(k, str)
                or not 0 < len(k) <= 1200
                or not isinstance(v, str)
                or len(v) > 64
            ):
                raise ValueError(key)
            if accounts and not re.fullmatch(r"anonymous|[a-f0-9]{12}", k):
                raise ValueError(key)
            if v.strip():
                out[k] = v.strip()
        return out

    history = cfg.get("priceHistory", {})
    if not isinstance(history, dict) or len(history) > 300:
        raise ValueError("priceHistory")
    n = 0
    for model, versions in history.items():
        if (
            not isinstance(model, str)
            or not model
            or len(model) > 200
            or not isinstance(versions, dict)
        ):
            raise ValueError("model")
        n += len(versions)
        for when, prices in versions.items():
            if (
                not isinstance(when, str)
                or date.fromisoformat(when).isoformat() != when
                or when < "2000-01-01"
                or when > "2099-12-31"
            ):
                raise ValueError("effective date")
            if (
                not isinstance(prices, list)
                or len(prices) != 3
                or not all(
                    type(p) in (int, float) and math.isfinite(p) and 0 <= p <= 1e6
                    for p in prices
                )
            ):
                raise ValueError("prices")
    if n > 1000:
        raise ValueError("rate count")
    fields = cfg.get("exportColumns", list(range(21)))
    if (
        not isinstance(fields, list)
        or not 0 < len(fields) <= 21
        or not all(type(i) is int and 0 <= i < 21 for i in fields)
        or len(set(fields)) != len(fields)
    ):
        raise ValueError("CSV fields")
    private = option("privateMode", (True, False), False)
    return dict(
        privateMode=private,
        exportColumns=sorted(fields),
        retention=option("retention", (-1, 0, 30, 90, 365), -1),
        schedule=option("schedule", ("off", "daily", "weekly"), "off"),
        copies=option("copies", range(1, 31), 5),
        maxMiB=option("maxMiB", range(32, 102401), 2048),
        anonymousExport=private or option("anonymousExport", (True, False), False),
        accountLabels=aliases("accountLabels", True),
        projectLabels=aliases("projectLabels"),
        priceHistory=history,
        titleTasks=option("titleTasks", (True, False), False),
        assignments=assignments(cfg.get("assignments", {})),
        spending=spending(cfg.get("spending", {})),
        taskNotes=task_notes(cfg.get("taskNotes", {})),
    )


class Prices:
    def __init__(self, base, cfg):
        self.base = {**base, **cfg["rates"]}
        self.history = {
            model: sorted(
                (int(datetime.fromisoformat(d).timestamp() * 1000), row)
                for d, row in entries.items()
            )
            for model, entries in cfg.get("priceHistory", {}).items()
            if entries
        }

    def ranges(self):
        for model in self.base.keys() | self.history.keys():
            rows = self.history.get(model, [])
            since = 0
            price = self.base.get(model)
            for at, rate in rows:
                if price is not None:
                    yield (model, since, at, *price)
                since, price = at, rate
            if price is not None:
                yield (model, since, 9223372036854775807, *price)

    def at(self, model, t):
        for when, row in reversed(self.history.get(model, ())):
            if when <= t:
                return row
        return self.base.get(model)
