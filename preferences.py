"""Validate UI state persisted by the local service."""

import datetime as dt
from reports import GROUPS, DIMS, SORT, UNITS, string


def validate(obj):
    if not isinstance(obj, dict):
        raise ValueError()

    def choice(key, values, default):
        x = string(obj.get(key, default))
        if x not in values:
            raise ValueError()
        return x

    preset = choice(
        "preset",
        {"today", "yesterday", "week", "month", "7", "14", "30", "90", "all", "custom"},
        "14",
    )
    dates = obj.get("custom", [])
    if not isinstance(dates, list) or len(dates) not in (0, 2):
        raise ValueError()
    if dates:
        a, b = (dt.date.fromisoformat(string(d, 10)) for d in dates)
        if a.year < 2000 or b.year > 2099 or a > b:
            raise ValueError()
    elif preset == "custom":
        raise ValueError()
    filters = obj.get("filters", {})
    if not isinstance(filters, dict) or set(filters) - DIMS:
        raise ValueError()
    filters = {k: string(v) for k, v in filters.items() if v}
    sorts = obj.get("sorts", {})
    if not isinstance(sorts, dict) or set(sorts) - {
        "projects",
        "models",
        "sessions",
        "tasks",
    }:
        raise ValueError()
    if any(string(x) not in SORT for x in sorts.values()):
        raise ValueError()
    return dict(
        preset=preset,
        custom=dates,
        unit=choice("unit", UNITS, "day"),
        filters=filters,
        sorts=sorts,
        group=choice("group", DIMS - {"kind", "project"}, "model"),
        sessionMode=choice("sessionMode", GROUPS - DIMS, "root"),
        tab=choice("tab", {"model", "project", "root"}, "project"),
    )
