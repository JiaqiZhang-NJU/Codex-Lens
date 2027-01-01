"""On-demand task accounting inside the report's read transaction."""

from bisect import bisect_right
from collections import defaultdict
from datetime import datetime
from hashlib import blake2s
import json
from math import ceil
from statistics import median

UNKNOWN = "unassigned"
PAGE = 15
LINES = 30


def key(sid, turn):
    if not turn:
        return UNKNOWN
    value = json.dumps([sid, turn], separators=(",", ":")).encode()
    return blake2s(value, digest_size=12).hexdigest()


def lineage(db):
    """Match children before date/model filtering. Reject ambiguous spans and loops."""
    rows = db.execute("""
    SELECT c.sid,c.turn,s.parent,min(c.start),max(c.end)
    FROM task_hours c JOIN threads s ON c.sid=s.sid
    WHERE c.turn<>'' AND c.sid IN (
       SELECT sid FROM threads WHERE parent<>'' UNION SELECT parent FROM threads WHERE parent<>'')
    GROUP BY c.sid,c.turn""")
    groups = defaultdict(list)
    assignments = {}
    for sid, turn, parent, a, b in rows:
        groups[sid].append((a, b, turn))
        if parent:
            assignments[sid, turn] = (parent, a, b)
    ids = {}
    starts = {}
    max_ends = {}
    for sid, spans in groups.items():
        spans.sort()
        starts[sid] = [a for a, b, t in spans]
        ids[sid] = {t for a, b, t in spans}
        greatest = 0
        max_ends[sid] = []
        for _, finish, _ in spans:
            greatest = max(greatest, finish)
            max_ends[sid].append(greatest)
    links = {}
    for child, (parent, a, b) in assignments.items():
        if parent not in groups or parent == child[0]:
            continue
        if child[1] in ids[parent]:
            links[child] = ((parent, child[1]), False)
            continue
        # Only infer when one parent span contains the complete child turn.
        stop = bisect_right(starts[parent], a)
        options = []
        for i in range(stop - 1, -1, -1):
            if max_ends[parent][i] < b or len(options) > 1:
                break
            _, end, turn = groups[parent][i]
            if b <= end:
                options.append(turn)
        if len(options) == 1:
            links[child] = ((parent, options[0]), True)
    resolved = {}
    for pair in links:
        seen = set()
        node = pair
        estimate = False
        while node in links:
            if node in seen or len(seen) >= 32:
                break
            seen.add(node)
            node, guess = links[node]
            estimate |= guess
        else:
            resolved[pair] = (node, estimate)
    return resolved


def source_key(sid, turn):
    # Missing turns can be assigned as one group per source session.
    if turn:
        return key(sid, turn)
    return blake2s(json.dumps([sid, None]).encode(), digest_size=12).hexdigest()


class Attribution:
    """Use identical grouping for the task board, recovery, budgets and reports."""

    def __init__(self, db, cfg):
        self.links = lineage(db)
        self.notes = cfg.get("taskNotes", {})
        self.overrides = cfg.get("assignments", {})

    def resolve(self, sid, turn):
        if self.overrides:
            src = source_key(sid, turn)
            target = self.overrides.get(src)
            if target:
                return src if target == "own" else target
        return key(*self.links.get((sid, turn), ((sid, turn), False))[0])

    def link(self, sid, turn):
        if self.overrides and source_key(sid, turn) in self.overrides:
            return 3
        if (sid, turn) in self.links:
            return 2 if self.links[sid, turn][1] else 1
        return 0

    def merged(self, k):
        return self.notes.get(k, {}).get("into") or k


def confidence(row):
    if row["k"] == UNKNOWN:
        return "unassigned"
    if row["inferredN"] or row["uncertainN"]:
        return "review"
    if row["manualN"]:
        return "manual"
    return "direct"


SUMS = """sum(n) n,sum(total) total,sum(i) i,sum(c) c,sum(w) w,sum(o) o,sum(q) q,
    sum(cost) cost,sum(missing) missing,sum(unknown) unknown,min(start) start,max(end) end,
    sum(agents) agents,sum(approval) approval,sum(inferred) inferred,sum(inferredN) inferredN, sum(manualN) manualN,sum(uncertainN) uncertainN"""


class Tasks:
    def __init__(self, report):
        self.r = report
        self.db = db = report.db
        self.notes = report.cfg.get("taskNotes", {})
        self.private = report.cfg["hideNames"]
        self.clause, self.args = report.where(True)
        group = Attribution(db, report.cfg)
        self.group = group
        db.create_function("taskid", 2, group.resolve, deterministic=True)
        db.create_function("relation", 2, group.link, deterministic=True)
        mult = "(1+priority)" if report.cfg["speed"] else "1"
        write = 2.5 if report.cfg["write12"] else 1.25
        db.execute(
            """CREATE TEMP VIEW priced_rows AS SELECT *,p0+p1+p2+p3 amount FROM priced_calls"""
        )
        db.execute(f"""CREATE TEMP VIEW task_prices AS
             SELECT h.*,h.sid id,s.parent,s.root,s.kind,
                {mult}*((uncached+write_units*{write})*inrate+read_units*readrate+output_units*outrate)/1e6 amount
             FROM task_hours h JOIN threads s USING(sid) LEFT JOIN prices
             ON h.model=prices.name AND h.slot>=prices.since AND h.slot<prices.until""")
        # Non-hour boundaries need original timestamps. Full slots use the incremental rollup.
        clause, args = report.where(report.partial)
        source = "priced_rows" if report.partial else "task_prices"
        db.execute(
            f"""CREATE TEMP TABLE atoms AS
          SELECT taskid(id,turn) base,relation(id,turn) link,id,turn,parent,kind,project,model,effort,
             sum(n) n,sum(i+o) total,sum(i) i,sum(c) c,sum(w) w,sum(o) o,sum(q) q,
             coalesce(sum(amount),0.0) cost,sum(CASE WHEN amount IS NULL THEN n ELSE 0 END) missing,
             sum(CASE WHEN amount IS NULL THEN i+o ELSE 0 END) unknown,
             min(start) start,max(end) end,
             CASE WHEN kind='agent' THEN sum(i+o) ELSE 0 END agents,
             CASE WHEN kind='review' THEN sum(i+o) ELSE 0 END approval,
             CASE WHEN relation(id,turn)=2 THEN sum(i+o) ELSE 0 END inferred,
             CASE WHEN relation(id,turn)=2 THEN sum(n) ELSE 0 END inferredN,
             CASE WHEN relation(id,turn)=3 THEN sum(n) ELSE 0 END manualN,
             CASE WHEN relation(id,turn)=0 AND (kind<>'main' OR turn='') THEN sum(n) ELSE 0 END uncertainN
          FROM {source} WHERE {clause}
          GROUP BY id,turn,project,model,effort""",
            args,
        )
        db.create_function("merged", 1, group.merged, deterministic=True)
        db.execute("ALTER TABLE atoms ADD COLUMN k TEXT")
        db.execute("UPDATE atoms SET k=merged(base)")
        db.execute("CREATE INDEX atom_key ON atoms(k)")
        db.execute(f"""CREATE TEMP TABLE board AS
           SELECT k,{SUMS},min(project) project,count(DISTINCT project) projects,
             min(model) model,count(DISTINCT model) models,min(effort) effort,
             count(DISTINCT effort) efforts,count(DISTINCT base) members,
             count(DISTINCT id) threads
           FROM atoms GROUP BY k""")
        db.execute("CREATE UNIQUE INDEX board_key ON board(k)")
        self.cached = None
        self.auto = {}
        if report.cfg.get("titleTasks") and not self.private and report.titles:
            for k, sid in db.execute(
                "SELECT k,id FROM atoms GROUP BY k,id ORDER BY (min(kind)='main') DESC,min(start),id"
            ):
                if (title := report.titles.get(sid)) and k not in self.auto:
                    self.auto[k] = str(title).strip()[:64]

    def label(self, row):
        k = row["k"]
        if k == UNKNOWN:
            return "未归属调用", []
        entry = self.notes.get(k, {}) if not self.private else {}
        label = (
            entry.get("name")
            or (self.auto[k] + " · " + k[:5].upper() if k in self.auto else "")
            or "任务 "
            + datetime.fromtimestamp(row["start"] / 1000).strftime("%m-%d %H:%M")
            + " · "
            + k[:5].upper()
        )
        return label, entry.get("tags", [])

    def present(self, row):
        name, tags = self.label(row)
        return dict(
            row,
            name=name,
            tags=tags,
            confidence=confidence(row),
            projectName=self.r.project(row["project"]),
        )

    def destinations(self):
        # Called only when choosing a different task, across the whole ledger.
        return [
            dict(k=r["k"], name=self.label(r)[0], start=r["start"], n=r["n"])
            for r in self.db.execute(
                "SELECT k,start,n FROM board WHERE k<>? ORDER BY start DESC,k",
                (UNKNOWN,),
            )
        ]

    def listing(self):
        db = self.db
        # Reconciliation covers every filtered call, even if the list is searched.
        totals = {}
        for row in db.execute(
            f"SELECT k=? vacant,count(*) items,{SUMS} FROM board GROUP BY vacant",
            (UNKNOWN,),
        ):
            totals["unassigned" if row["vacant"] else "assigned"] = dict(row)
        empty = {
            k: 0
            for k in "items n total i c w o q cost missing unknown agents approval inferred inferredN manualN uncertainN".split()
        }
        assigned = totals.get("assigned", empty)
        other = totals.get("unassigned", empty)
        order = self.r.sort
        if order not in {"start", "end", "total", "n", "q", "cost"}:
            raise ValueError("order")
        search = ""
        if self.r.search:

            def match(k, project, start, model):
                name, tags = self.label(dict(k=k, start=start))
                words = [name, *tags, self.r.project(project), model]
                return self.r.search in " ".join(words).casefold()

            db.create_function("matchTask", 4, match)
            search = """ AND (matchTask(k,project,start,model) OR
              ((models>1 OR projects>1) AND EXISTS (SELECT 1 FROM atoms p WHERE p.k=board.k
                  AND matchTask(board.k,p.project,board.start,p.model))))"""
        found = db.execute(
            "SELECT count(*) FROM board WHERE k<>?" + search, (UNKNOWN,)
        ).fetchone()[0]
        page = max(1, min(self.r.page, ceil(found / PAGE)))
        rows = db.execute(
            f"""SELECT * FROM board WHERE k<>? {search}
              ORDER BY {order} DESC,k LIMIT ? OFFSET ?""",
            (UNKNOWN, PAGE, (page - 1) * PAGE),
        )
        items = [self.present(r) for r in rows]
        return dict(
            assigned=assigned, unassigned=other, list=items, found=found, page=page
        )

    def comparisons(self, k, row):
        if k == UNKNOWN:
            return None
        tags = set(self.notes.get(k, {}).get("tags", [])) if not self.private else set()
        peers = []
        if tags:
            ids = [
                (x,)
                for x, m in self.notes.items()
                if tags.intersection(m.get("tags", []))
            ]
            self.db.execute("CREATE TEMP TABLE similar(k TEXT PRIMARY KEY)")
            self.db.executemany("INSERT INTO similar VALUES(?)", ids)
            peers = list(
                self.db.execute(
                    "SELECT * FROM board JOIN similar USING(k) WHERE end<? AND k<>? ORDER BY end DESC LIMIT 60",
                    (row["start"], k),
                )
            )
        basis = "标签"
        if len(peers) < 3:
            basis = "项目"
            peers = (
                list(
                    self.db.execute(
                        """SELECT * FROM board WHERE k<>? AND k<>? AND end<? AND projects=1 AND project=?
                ORDER BY end DESC LIMIT 60""",
                        (UNKNOWN, k, row["start"], row["project"]),
                    )
                )
                if row["projects"] == 1
                else []
            )
        if len(peers) < 3:
            return dict(n=len(peers), basis=basis)

        def budget(points):
            costs = [p["cost"] for p in points if not p["missing"]]

            def upper(arr):
                return sorted(arr)[ceil(0.75 * len(arr)) - 1] if arr else None

            return dict(
                n=len(points),
                tokens=median(p["total"] for p in points),
                buffer=upper([p["total"] for p in points]),
                priced=len(costs),
                cost=median(costs) if len(costs) >= 3 else None,
                budget=upper(costs) if len(costs) >= 3 else None,
            )

        groups = defaultdict(list)
        for x in peers:
            if x["efforts"] == 1 and x["models"] == 1:
                groups[x["model"], x["effort"]].append(x)
        breakdown = [
            dict(model=m, effort=e, **budget(g))
            for (m, e), g in sorted(groups.items(), key=lambda x: -len(x[1]))[:8]
        ]
        result = budget(peers)
        savings = [
            max(0, round(row["total"] - result[p])) for p in ("buffer", "tokens")
        ]
        return dict(basis=basis, breakdown=breakdown, savings=savings, **result)

    def changes(self, row, peers):
        """Only coincident observations, never distribute account usage across tasks."""
        if row["k"] == UNKNOWN or row["start"] == row["end"]:
            return []
        accounts = self.db.execute("""SELECT account,count(*) n,sum(i+o) amount FROM chosen
          WHERE provider IN ('openai','未知') AND billing<>'api' AND kind<>'review' AND account<>'anonymous'
          GROUP BY account""").fetchall()
        if len(accounts) != 1:
            return []
        account, count, tokens = accounts[0]
        start, end = row["start"], row["end"]
        samples = self.db.execute(
            """SELECT t,plan,windows FROM samples WHERE account=? AND t BETWEEN ? AND ? AND hidden=0 ORDER BY t,rowid""",
            (account, start - 600000, end),
        )
        baseline = {}
        last = {}
        invalid = set()
        for t, plan, windows in samples:
            for minutes, reset, used in json.loads(windows):
                if reset < t or t < reset - minutes * 60000 - 120000:
                    continue
                if t <= start:
                    baseline[minutes] = (t, plan, reset, used)
                elif minutes in baseline:
                    _, tier, r, u = baseline[minutes]
                    if (
                        plan != tier
                        or abs(reset - r) > 120000
                        or used < last.get(minutes, [0, u])[1] - 1
                    ):
                        invalid.add(minutes)
                    last[minutes] = (t, used)
        result = []
        for m, (b, v) in last.items():
            a, _, r, u = baseline[m]
            if m in invalid or r < end or b < end - 600000 or v < u:
                continue
            others = (
                self.db.execute(
                    """SELECT count(*) FROM calls c JOIN threads s USING(sid)
             WHERE c.account=? AND c.t BETWEEN ? AND ? AND c.hidden=0 AND c.billing<>'api'
             AND c.provider IN ('','openai') AND s.kind<>'review'""",
                    (account, a, end),
                ).fetchone()[0]
                - count
            )
            delta = round(v - u, 3)
            # Observed account-to-token ratio is just a rough planning aid.
            estimate = None
            if (
                peers
                and peers["n"] >= 3
                and others == 0
                and tokens == row["total"]
                and tokens > 0
                and b == end
                and delta >= 1
                and count >= 4
                and v < 100
            ):
                estimate = round(peers["buffer"] * delta / tokens, 2)
            result.append(
                dict(
                    minutes=m,
                    change=delta,
                    start=a,
                    end=b,
                    other=max(0, others),
                    estimate=estimate,
                )
            )
        return result

    def inspect(self, k):
        db = self.db
        row = db.execute("SELECT * FROM board WHERE k=?", (k,)).fetchone()
        if not row:
            raise ValueError("unknown task")
        # Keep original row IDs to avoid counting one call twice when a turn has multiple models.
        db.execute(
            f"""CREATE TEMP TABLE chosen AS SELECT p.* FROM priced_rows p
         JOIN (SELECT DISTINCT id AS who,turn AS which FROM atoms WHERE k=?) selected
         ON p.id=selected.who AND p.turn=selected.which WHERE {self.clause}""",
            [k, *self.args],
        )
        db.execute("CREATE INDEX chosen_time ON chosen(t,rid)")
        peers = self.comparisons(k, row)
        totals = self.present(row)
        roles = [
            dict(r)
            for r in db.execute(
                f"""SELECT kind,link,{SUMS},count(DISTINCT id) threads FROM atoms WHERE k=? GROUP BY kind,link ORDER BY total DESC""",
                (k,),
            )
        ]
        models = [
            dict(r)
            for r in db.execute(
                f"""SELECT model,effort,{SUMS} FROM atoms WHERE k=? GROUP BY model,effort ORDER BY total DESC LIMIT 12""",
                (k,),
            )
        ]
        history = {}
        anomalies = []
        counts = dict(context=0, cache=0)
        labels = {}
        # Inspect each model stream independently; an intervening agent is not a cache loss.
        for t, sid, turn, model, i, c, kind in db.execute(
            "SELECT t,id,turn,model,i,c,kind FROM chosen ORDER BY t,rid"
        ):
            labels.setdefault(sid, len(labels) + 1)
            if not turn:
                continue
            group = (sid, turn, model)
            hit = c / max(i, 1)
            if group in history:
                anchor, previous, ratio = history[group]
                if (i >= 1.25 * previous and i - previous >= 4000) or (
                    i >= 2 * anchor and i - anchor >= 8000
                ):
                    counts["context"] += 1
                    if len(anomalies) < 12:
                        anomalies.append(
                            dict(
                                t=t,
                                type="context",
                                before=previous if i - previous >= 4000 else anchor,
                                after=i,
                                kind=kind,
                            )
                        )
                    anchor = i
                if (
                    min(previous, i) >= 1000
                    and ratio - hit >= 0.2 - 1e-9
                    and i - c >= 1000
                ):
                    counts["cache"] += 1
                    if len(anomalies) < 12:
                        anomalies.append(
                            dict(
                                t=t,
                                type="cache",
                                before=round(100 * ratio, 1),
                                after=round(100 * hit, 1),
                                kind=kind,
                            )
                        )
            else:
                anchor = i
            history[group] = (anchor, i, hit)
        edges = []
        for sid, parent, kind, link, amount in db.execute(
            """SELECT id,parent,kind,link,sum(total) amount FROM atoms WHERE k=? GROUP BY id,link ORDER BY amount DESC LIMIT 20""",
            (k,),
        ):
            edges.append(
                dict(
                    id=labels[sid],
                    parent=labels.get(parent),
                    kind=kind,
                    link=link,
                    total=amount,
                )
            )
        sources = [
            dict(
                key=source_key(sid, turn),
                id=labels[sid],
                kind=kind,
                link=link,
                missingTurn=not turn,
                n=n,
                total=total,
                start=start,
            )
            for sid, turn, kind, link, n, total, start in db.execute(
                """SELECT id,turn,kind,link,sum(n),sum(total),min(start) FROM atoms WHERE k=?
                GROUP BY id,turn ORDER BY link=2 DESC,link=3 DESC, sum(total) DESC,id,turn""",
                (k,),
            )
        ]
        width = max(60000, ceil((row["end"] - row["start"] + 1) / 16))
        trend = [
            dict(slot=slot, n=n, total=amount, cost=cost or 0, missing=missing)
            for slot, n, amount, cost, missing in db.execute(
                """SELECT (t-?)/? bucket,count(*),sum(i+o),sum(amount),sum(amount IS NULL)
                FROM chosen GROUP BY bucket ORDER BY bucket""",
                (row["start"], width),
            )
        ]
        self.labels = labels
        return dict(
            sources=sources,
            trend=trend,
            bucket=width,
            bill=totals,
            roles=roles,
            modelCosts=models,
            peers=peers,
            accounts=self.changes(row, peers),
            anomalies=anomalies,
            counts=counts,
            edges=edges,
        )

    def detail(self):
        k = self.r.p.get("task")
        if not isinstance(k, str) or not 0 < len(k) <= 24:
            raise ValueError("task")
        if self.cached is None:
            self.cached = self.inspect(k)
        page = max(1, min(self.r.page, ceil(self.cached["bill"]["n"] / LINES)))
        items = []
        for r in self.db.execute(
            """SELECT t,id,kind,model,effort,i,c,w,o,q,i+o total,amount cost FROM chosen
             ORDER BY t,rid LIMIT ? OFFSET ?""",
            (LINES, (page - 1) * LINES),
        ):
            items.append(dict(r, id=self.labels[r["id"]]))
        return dict(
            self.cached,
            page=page,
            items=items,
            snapshot=getattr(self.r, "snapshot", None),
        )
