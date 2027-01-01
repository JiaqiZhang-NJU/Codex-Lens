"""Calendar-aware local recaps. All fields are numeric, fixed labels or derived dates."""

from datetime import date, datetime, time, timedelta
from collections import defaultdict
from calendar import monthrange
from metrics import RATES
from storage import stamp


def bounds(anchor, period):
    day = date.fromisoformat(anchor)
    if day.isoformat() != anchor or not 2000 <= day.year < 2100:
        raise ValueError("date")
    if period == "day":
        start, end = day, day + timedelta(days=1)
    elif period == "week":
        start = day - timedelta(days=day.weekday())
        end = start + timedelta(days=7)
    elif period == "month":
        start = day.replace(day=1)
        end = start + timedelta(days=monthrange(day.year, day.month)[1])
    elif period == "year":
        start = date(day.year, 1, 1)
        end = date(day.year + 1, 1, 1)
    else:
        raise ValueError("period")
    return start, end


def dates(anchor, period):
    return tuple(stamp(datetime.combine(d, time.min)) for d in bounds(anchor, period))


def recent(db, today):
    """Prepare the four most recent completed summaries even if the browser is closed."""
    intervals = []
    if not 2001 <= today.year < 2100:
        return []
    for period in ("day", "week", "month", "year"):
        start = bounds(today.isoformat(), period)[0]
        last = (start - timedelta(days=1)).isoformat()
        intervals.append((period, last, *dates(last, period)))
    first = min(a for _, _, a, _ in intervals)
    until = max(b for _, _, _, b in intervals)
    rows = list(
        db.execute(
            """SELECT d,sum(n),sum(i+o),sum(c),sum(o) FROM hourly
        WHERE slot>=? AND slot<? GROUP BY d""",
            (first, until),
        )
    )
    results = []
    for period, last, a, b in intervals:
        entries = [r for r in rows if a <= r[0] < b]
        n, total, cached, output = (sum(x[i] for x in entries) for i in range(1, 5))
        results.append(
            dict(
                period=period,
                anchor=last,
                active=len(entries),
                n=n,
                total=total,
                cached=cached,
                output=output,
            )
        )
    return results


def metrics(record):
    return {
        k: record[k]
        for k in ("n", "i", "o", "c", "q", "total", "missing", "unknown", "cost")
    }


def generate(report):
    kind = report.p["period"]
    start, end = bounds(report.p["anchor"], kind)
    today = datetime.fromtimestamp(report.now / 1000).date()
    if start > today:
        raise ValueError("future")
    until = min(today, end - timedelta(days=1))
    series = []
    index = {}
    day = start
    while day < end:
        item = dict(
            date=day.isoformat(),
            hours=[0] * 24,
            total=0,
            n=0,
            weekday=day.weekday(),
            future=day > until,
        )
        index[day] = item
        series.append(item)
        day += timedelta(days=1)

    summary = report.aggregate()
    hours = [0] * 24
    for slot, n, total in report.db.execute(
        """SELECT slot,sum(n),sum(i+o) FROM hourly WHERE slot>=? AND slot<? GROUP BY slot""",
        (report.a, report.b),
    ):
        instant = datetime.fromtimestamp(slot / 1000)
        item = index[instant.date()]
        item["total"] += total
        item["n"] += n
        item["hours"][instant.hour] += total
        hours[instant.hour] += total
    best = run = active = 0
    top = max(series, key=lambda d: d["total"])
    for item in series:
        if item["future"]:
            break
        if item["n"]:
            run += 1
            active += 1
            best = max(best, run)
        else:
            run = 0
    # Never send project names, custom model identifiers, aliases, tags or account data.
    groups = defaultdict(lambda: dict(n=0, total=0, unknown=0, cost=0, missing=0))
    for row in report.aggregate("model"):
        name = row["key"] if row["key"] in RATES else "其他模型"
        for k in groups[name]:
            groups[name][k] += row[k]
    models = sorted(
        [dict(model=k, **v) for k, v in groups.items()], key=lambda row: -row["total"]
    )
    projects = [metrics(row) for row in report.aggregate("project", 5)]
    board = report.task_board()
    tasks = board.db.execute(
        "SELECT count(*),coalesce(sum(total),0),coalesce(sum(inferred),0),coalesce(sum(manualN),0) FROM board WHERE k<>'unassigned'"
    ).fetchone()
    leaders = [
        metrics(row)
        for row in board.db.execute(
            "SELECT * FROM board WHERE k<>'unassigned' ORDER BY total DESC,k LIMIT 5"
        )
    ]
    return dict(
        summary=metrics(summary),
        period=kind,
        start=start.isoformat(),
        end=(end - timedelta(days=1)).isoformat(),
        through=until.isoformat(),
        days=series,
        hours=hours,
        active=active,
        best=best,
        streak=run,
        peak=hours.index(max(hours)),
        peakDay=top["date"],
        peakTokens=top["total"],
        projectRanks=projects,
        models=models,
        taskCount=tasks[0],
        assigned=tasks[1],
        inferred=tasks[2],
        manual=tasks[3],
        leaders=leaders,
    )
