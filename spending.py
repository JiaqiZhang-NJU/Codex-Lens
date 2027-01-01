"""Project month and whole-task thresholds. Read data with the same cost rules as the dashboard."""

from contextlib import closing
from datetime import datetime, timedelta

from storage import stamp


def periods(now):
    current = datetime.fromtimestamp(now / 1000)
    start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    return stamp(start), stamp((start + timedelta(days=32)).replace(day=1))


def read(folder, cfg, titles, paths, now):
    from reports import Report

    goals = cfg["spending"]
    if not any(goals.values()):
        return []
    rows = []
    start, until = periods(now)
    with closing(
        Report(folder, cfg, titles, {"route": "limits", "now": now}, paths)
    ) as report:
        projects = {}
        if goals["project"]:
            projects = {
                x["key"]: x
                for x in report.aggregate(
                    "project", where=report.where(False, start, now + 1)
                )
            }
        group = report.task_board() if goals["task"] else None
        for kind, values in goals.items():
            for k, limits in values.items():
                if kind == "project":
                    rec = projects.get(k)
                    title = report.project(k)
                    expires = until
                else:
                    rec = report.db.execute(
                        "SELECT * FROM board WHERE k=?", (k,)
                    ).fetchone()
                    title = group.label(rec)[0] if rec else "任务 " + k[:5].upper()
                    expires = 4102444800000
                used = rec["total"] if rec else 0
                cost = rec["cost"] if rec else 0
                missing = rec["missing"] if rec else 0
                exceeded = []
                if limits["tokens"] and used >= limits["tokens"]:
                    exceeded.append("tokens")
                if limits["usd"] and cost >= limits["usd"]:
                    exceeded.append("usd")
                rows.append(
                    dict(
                        kind=kind,
                        key=k,
                        title=title,
                        limits=limits,
                        tokens=used,
                        usd=cost,
                        missing=missing,
                        exceeded=exceeded,
                        expires=expires,
                        found=bool(rec),
                    )
                )
    return sorted(rows, key=lambda x: not x["exceeded"])
