"""Validated local preferences for retention, per-user labels and dated price changes."""

from datetime import date, datetime
import math
import re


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
    return dict(
        retention=option("retention", (-1, 0, 30, 90, 365), -1),
        schedule=option("schedule", ("off", "daily", "weekly"), "off"),
        copies=option("copies", range(1, 31), 5),
        maxMiB=option("maxMiB", range(32, 102401), 2048),
        anonymousExport=option("anonymousExport", (True, False), False),
        accountLabels=aliases("accountLabels", True),
        projectLabels=aliases("projectLabels"),
        priceHistory=history,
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
