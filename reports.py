"""Read-only analysis queries, bounded pages and consistent per-call CSV exports."""

from calendar import monthrange
import csv
from datetime import datetime, timedelta
import re
import sqlite3
from functools import lru_cache

from metrics import RATES
from policy import Prices
from storage import FIELDS, stamp, times

DIMS = {"project", "model", "kind", "effort", "tier", "provider", "account", "billing"}
GROUPS = DIMS | {"id", "root"}
SORT = {"n", "total", "q", "cost", "end"}
UNITS = {"day": "d", "month": "m", "hour": "slot"}
END = 4102444800000
HEADERS = [
    "本地时间",
    "项目目录",
    "会话 ID",
    "父会话 ID",
    "轮次 ID",
    "角色",
    "提供方",
    "模型",
    "推理强度",
    "服务档位",
    "输入",
    "缓存命中",
    "缓存写入",
    "未命中输入(含写入)",
    "输出",
    "其中推理",
    "总 Token",
    "API 等值 USD",
    "记录来源",
    "账号代号",
    "计费来源",
]
BILLS = {"plan": "订阅", "api": "API", "unknown": "未知来源"}
KIND = {"main": "主会话", "review": "自动审批", "agent": "子智能体"}

STATS = """
sum(n) as n,sum(i) as i,sum(c) as c,sum(w) as w,sum(o) as o,sum(q) as q,sum(i+o) as total,
sum(p0+p1+p2+p3) as cost,sum(p0) as p0,sum(p1) as p1,sum(p2) as p2,sum(p3) as p3,
sum(case when p0 is null then n else 0 end) as missing,
sum(case when p0 is null then i+o else 0 end) as unknown,
min(start) as start,max(end) as end,count(distinct id) as ids,count(distinct model) as models,
min(id) as first_id,min(project) as first_project,min(kind) as first_kind
"""


def integer(n, lo, hi):
    if type(n) is not int or not lo <= n <= hi:
        raise ValueError("range")
    return n


def string(s, n=1200):
    if not isinstance(s, str) or len(s) > n:
        raise ValueError("invalid string")
    s.encode("utf8")
    return s


def ranges(now):
    dt = datetime.fromtimestamp(now / 1000)
    midnight = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    a = midnight.replace(day=1)
    prev = (a - timedelta(days=1)).replace(day=1)
    previous_dt = dt.replace(
        year=prev.year,
        month=prev.month,
        day=min(dt.day, monthrange(prev.year, prev.month)[1]),
    )
    for unit, start, past, until in [
        ("day", midnight, midnight - timedelta(days=1), dt - timedelta(days=1)),
        (
            "week",
            midnight - timedelta(days=dt.weekday()),
            midnight - timedelta(days=dt.weekday() + 7),
            dt - timedelta(days=7),
        ),
        ("month", a, prev, previous_dt),
    ]:
        yield unit, stamp(start), stamp(past), min(stamp(start), stamp(until) + 1)


def safe(v):
    text = str(v)
    return "'" + text if re.match(r"^[\s\ufeff]*[=+@\-\t\r\n]", text) else text


def report_row(r):
    x = {k: (v if v is not None else 0) for k, v in dict(r).items()}
    x["parts"] = [x.pop(f"p{i}") for i in range(4)]
    x["ids"] = {"size": x["ids"]}
    x["models"] = {"size": x["models"]}
    x["first"] = {
        "s": {"kind": x.pop("first_kind")},
        "id": x.pop("first_id"),
        "project": x.pop("first_project"),
    }
    return x


class Report:
    def __init__(self, folder, settings, titles, params, paths=None):
        if not isinstance(params, dict):
            raise ValueError()
        self.folder = folder
        self.p = params
        self.route = string(params.get("route", "overview"), 30)
        self.a = integer(params.get("a", 0), 0, END)
        self.b = integer(params.get("b", END), self.a + 1, END)
        self.now = integer(params.get("now", self.b - 1), 0, END)
        self.page = integer(params.get("page", 1), 1, 100000000)
        self.sort = string(params.get("sort", "total"))
        self.unit = string(params.get("unit", "day"))
        if self.route == "digest":
            from digest import dates

            self.a, self.b = dates(params.get("anchor", ""), params.get("period"))
            today = datetime.fromtimestamp(self.now / 1000).replace(
                hour=0, minute=0, second=0, microsecond=0
            )
            self.b = min(self.b, stamp(today + timedelta(days=1)))
        self.search = string(params.get("search", "")).strip().casefold()
        self.key = string(params.get("key", "project"))
        if self.route == "projects":
            self.key = "project"
        if self.route == "sessions" and self.key not in ("id", "root"):
            self.key = "root"
        if self.route == "models" and self.key not in DIMS:
            self.key = "model"
        if self.unit not in UNITS or self.sort not in SORT or self.key not in GROUPS:
            raise ValueError()
        self.filters = params.get("filters", {})
        if not isinstance(self.filters, dict) or set(self.filters) - GROUPS:
            raise ValueError()
        self.filters = {k: string(v) for k, v in self.filters.items() if v != ""}
        if self.route == "digest":
            self.filters = {}
        self.cfg = settings
        self.titles = titles
        self.paths = paths or {}
        self.thread_info = {}
        self.projects = {}
        self.prices = Prices(RATES, settings)
        self.db = sqlite3.connect(
            (folder / "usage.db").resolve().as_uri() + "?mode=ro",
            uri=True,
            timeout=15,
            check_same_thread=False,
        )
        self.db.row_factory = sqlite3.Row
        try:
            self.prepare()
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    def prepare(self):
        db = self.db
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA cache_size=-6144")
        db.execute("BEGIN")
        db.execute(
            "CREATE TEMP TABLE prices(name TEXT,since INTEGER,until INTEGER,inrate REAL,readrate REAL,outrate REAL,PRIMARY KEY(name,since))"
        )
        db.executemany(
            "INSERT INTO prices VALUES(?,?,?,?,?,?)",
            self.prices.ranges(),
        )
        speed = "(1+priority)" if self.cfg["speed"] else "1"
        write = 2.5 if self.cfg["write12"] else 1.25
        db.execute(f"""CREATE TEMP VIEW priced AS
          SELECT h.*,h.sid as id,s.kind,s.root,
           uncached*inrate*{speed}/1e6 p0,read_units*readrate*{speed}/1e6 p1,
           write_units*inrate*{speed}*{write}/1e6 p2,output_units*outrate*{speed}/1e6 p3
          FROM hourly h JOIN threads s USING(sid) LEFT JOIN prices ON h.model=prices.name AND h.slot>=prices.since AND h.slot<prices.until""")
        db.execute("""CREATE TEMP VIEW raw AS
          SELECT c.rowid as rid,c.sid as id,c.sid,c.t,c.model,c.effort,c.tier,c.i,c.c,c.w,c.o,c.q,c.turn,c.derived,
           coalesce(nullif(c.provider,''),'未知') as provider,coalesce(nullif(c.account,''),'anonymous') as account,
           c.billing,coalesce(nullif(c.path,''),nullif(s.path,''),nullif(r.path,''),'未记录项目') as path,
           c.project,c.slot,c.d,c.m,c.factor,c.output_factor,c.priority,s.kind,s.parent,s.fork,s.root,s.archive
          FROM calls c JOIN threads s ON s.sid=c.sid LEFT JOIN threads r ON s.root=r.sid WHERE c.hidden=0""")
        self.partial = any(
            t not in (0, END) and t != times(t // 60000)[0] for t in (self.a, self.b)
        )
        db.execute(f"""CREATE TEMP VIEW priced_calls AS
           SELECT raw.*,1 n,t start,t end,
            (i-c-w)*factor*inrate*{speed}/1e6 p0,c*factor*readrate*{speed}/1e6 p1,
            w*factor*inrate*{speed}*{write}/1e6 p2,o*output_factor*outrate*{speed}/1e6 p3
           FROM raw LEFT JOIN prices ON raw.model=prices.name AND t>=prices.since AND t<prices.until""")
        self.private = None
        if self.cfg["hideNames"]:
            self.private = {
                p: f"项目 {i:03}"
                for i, (p,) in enumerate(
                    db.execute("SELECT DISTINCT project FROM hourly ORDER BY project"),
                    1,
                )
            }
        if self.search:
            db.create_function(
                "matches", 1, lru_cache(maxsize=1024)(self.match), deterministic=True
            )

    def thread(self, sid):
        if not sid:
            return {}
        if sid not in self.thread_info:
            row = self.db.execute(
                "SELECT sid AS id,kind,parent,fork,path,provider,archive FROM threads WHERE sid=?",
                (sid,),
            ).fetchone()
            self.thread_info[sid] = (
                dict(row, title=self.titles.get(sid, ""))
                if row
                else {"id": sid, "kind": "main"}
            )
        return self.thread_info[sid]

    def project(self, p):
        if not p:
            return ""
        if p not in self.projects:
            path = self.paths.get(p)
            if not path:
                r = self.db.execute(
                    "SELECT path FROM calls WHERE project=? AND path<>'' LIMIT 1", (p,)
                ).fetchone()
                path = r[0] if r else p
            parts = path.split("/")
            label = parts[-1]
            if len(parts) > 1 and re.fullmatch(r"20\d\d-\d\d-\d\d", parts[-2]):
                label = parts[-2][5:] + " / " + label
            label = self.cfg["projectLabels"].get(p, label)
            if self.private is not None:
                label = self.private.get(p, "项目")
            self.projects[p] = [path, label]
        return self.projects[p][1]

    def match(self, x):
        key = self.key
        if key in ("root", "id"):
            t = self.thread(x)
            value = KIND.get(t.get("kind"), "") + " " + x[-8:]
            if not self.cfg["hideNames"]:
                value += " " + x + " " + t.get("title", "") + " " + t.get("path", "")
        elif key == "project":
            value = self.project(x) + ("" if self.private is not None else " " + x)
        else:
            value = (
                x
                + " "
                + BILLS.get(x, "")
                + " "
                + KIND.get(x, "")
                + " "
                + x.replace("-", " ")
            )
        if key == "account" and not self.cfg["hideNames"]:
            value += " " + self.cfg["accountLabels"].get(x, "")
        return self.search in value.casefold()

    def where(self, raw=False, a=None, b=None, filters=None, search=False):
        field = "t" if raw else "slot"
        clause = f"{field}>=? AND {field}<?"
        args = [self.a if a is None else a, self.b if b is None else b]
        for k, x in (self.filters if filters is None else filters).items():
            clause += f" AND {k}=?"
            args.append(x)
        if search and self.search:
            clause += f" AND matches({self.key})"
        return clause, args

    def aggregate(
        self, key="", limit=0, page=1, order="total", extra="", where=None, search=False
    ):
        exact = self.partial and where is None
        source = "priced_calls" if exact else "priced"
        clause, args = where or self.where(exact)
        select = f"{key} AS key," if key else ""
        group = f" GROUP BY {key}" if key else ""
        if search and self.search:
            group += f" HAVING matches({key})"
        if key and order:
            group += f" ORDER BY {order} DESC,key"
        if limit:
            select += "count(*) over() AS found,"
            group += " LIMIT ? OFFSET ?"
            args = args + [limit, (page - 1) * limit]
        rows = self.db.execute(
            "SELECT "
            + select
            + STATS
            + " FROM "
            + source
            + " WHERE "
            + clause
            + extra
            + group,
            args,
        )
        result = [report_row(r) for r in rows]
        if not key:
            return result[0]
        if not result and page > 1:
            return self.aggregate(key, limit, 1, order, extra, where, search)
        return result

    def compare(self):
        def period(a, b, key):
            boundary = times((b - 1) // 60000)[0]
            sums = {}
            for table, raw, cols, start, end in [
                ("priced", False, "sum(i+o),sum(n)", a, boundary),
                ("raw", True, "sum(i+o),count(*)", max(a, boundary), b),
            ]:
                if start >= end:
                    continue
                clause, args = self.where(raw, start, end)
                rows = self.db.execute(
                    f"SELECT {key},{cols} FROM {table} WHERE {clause} GROUP BY {key} ORDER BY {key}",
                    args,
                )
                for t, n, calls in rows:
                    old = sums.get(t, (0, 0))
                    sums[t] = (old[0] + n, old[1] + calls)
            return dict(
                total=sum(v[0] for v in sums.values()),
                n=sum(v[1] for v in sums.values()),
            ), sums

        cards = {}
        for unit, a, prev, end in ranges(self.now):
            key = "slot" if unit == "day" else "d"
            x, p = period(a, self.now + 1, key)
            y, _ = period(prev, end, key)
            if unit == "day":
                ticks = range(a, self.now + 1, 3600000)
            else:
                start = datetime.fromtimestamp(a / 1000)
                ticks = [
                    stamp(start + timedelta(days=i))
                    for i in range(
                        (
                            datetime.fromtimestamp(self.now / 1000).date()
                            - start.date()
                        ).days
                        + 1
                    )
                ]
            cards[unit] = dict(
                x=x,
                y=y,
                points=[p.get(t, (0, 0))[0] for t in ticks],
                pct=(x["total"] / y["total"] - 1) * 100 if y["total"] else None,
            )
        return cards

    def labels(self, rows, key):
        for row in rows:
            if key == "project":
                self.project(row["key"])
            if key in ("id", "root"):
                self.thread(row["key"])
                self.project(row["first"]["project"])

    def metadata(self):
        return dict(projects=self.projects, threads=list(self.thread_info.values()))

    def options(self):
        fields = {}
        for k in sorted(DIMS):
            if k == "kind":
                sql = "SELECT DISTINCT kind FROM threads WHERE n>0 ORDER BY kind"
            else:
                sql = f"SELECT DISTINCT {k} FROM hourly ORDER BY {k}"
            fields[k] = [r[0] for r in self.db.execute(sql)]
        for k in fields["project"]:
            self.project(k)
        return dict(options=fields, **self.metadata())

    def task_board(self):
        from tasks import Tasks

        if not hasattr(self, "_tasks"):
            self._tasks = Tasks(self)
        return self._tasks

    def query(self):
        route = self.route
        if route == "destinations":
            return dict(choices=self.task_board().destinations())
        if route == "digest":
            from digest import generate

            return generate(self)
        if route in ("settings", "quota"):
            return {}
        out = {"summary": self.aggregate()}
        if "project" in self.filters:
            self.project(self.filters["project"])
        if route == "tasks":
            out.update(self.task_board().listing())
        if route in ("overview", "reports", "costs"):
            out["bins"] = self.aggregate(UNITS[self.unit], order="")
        if route == "overview":
            out["cards"] = self.compare()
            out["models"] = self.aggregate("model", 3)
        if route in ("overview", "projects", "sessions", "models"):
            compact = route == "overview"
            order = ("end" if self.key == "root" else "total") if compact else self.sort
            rows = self.aggregate(
                self.key,
                5 if compact else 15,
                1 if compact else self.page,
                order,
                search=not compact,
            )
            if self.search:
                self.thread_info.clear()
                self.projects.clear()
                if "project" in self.filters:
                    self.project(self.filters["project"])
            self.labels(rows, self.key)
            out.update(list=rows, found=rows[0]["found"] if rows else 0)
        if route == "quality":
            out.update(
                unpriced=self.aggregate("model", extra=" AND p0 IS NULL"),
                billing=self.aggregate("billing"),
            )
        if route == "costs":
            import spending

            out["limits"] = spending.read(
                self.folder, self.cfg, self.titles, self.paths, self.now
            )
            out["unpriced"] = self.aggregate("model", extra=" AND p0 IS NULL")
            a = stamp(
                datetime.fromtimestamp(self.now / 1000).replace(
                    day=1, hour=0, minute=0, second=0, microsecond=0
                )
            )
            where = self.where(False, a, self.now + 1)
            out["monthly"] = self.aggregate(
                extra=" AND provider='openai' AND billing='plan' AND kind<>'review'",
                where=where,
            )
            models = self.aggregate("model", 15, self.page, order="cost")
            out.update(list=models, found=models[0]["found"] if models else 0)
            x = out["summary"]
            threshold = min(0.5, x["c"] / max(1, x["i"]) - 0.15)
            projects = self.aggregate("project", 3)
            sessions = self.aggregate("id", 3)
            clause, args = self.where()
            low = self.db.execute(
                f"""SELECT id AS key,{STATS} FROM priced WHERE {clause} GROUP BY id
             HAVING sum(n)>=3 AND sum(i)>=1000 AND 1.0*sum(c)/sum(i)<? ORDER BY sum(i-c) DESC LIMIT 5""",
                args + [threshold],
            )
            low = [report_row(r) for r in low]
            self.labels(projects, "project")
            self.labels(sessions + low, "id")
            out["insights"] = dict(
                projects=projects,
                sessions=sessions,
                effort=self.aggregate("effort"),
                agents=self.aggregate(extra=" AND kind='agent'"),
                low=low,
            )
        return dict(out, **self.metadata())

    def detail(self):
        if self.route == "tasks":
            return self.task_board().detail()
        page = self.page
        clause, args = self.where(True)
        total = self.aggregate()
        page = max(1, min(page, (total["n"] + 29) // 30))
        q = (
            "SELECT id,project,"
            + FIELDS
            + " FROM raw WHERE "
            + clause
            + " ORDER BY t DESC,rid DESC LIMIT 30 OFFSET ?"
        )
        items = []
        for row in self.db.execute(q, args + [(page - 1) * 30]):
            self.thread(row[0])
            self.project(row[1])
            items.append([row[0], list(row)[2:]])
        return dict(
            items=items,
            total=total,
            page=page,
            snapshot=getattr(self, "snapshot", None),
            **self.metadata(),
        )

    def csv(self, fp, policy=None, preview=False):
        policy = policy or self.cfg
        search = self.route in ("projects", "sessions", "models") and bool(self.search)
        clause, args = self.where(True, search=search)
        source = "raw"
        if self.route == "tasks":
            self.task_board().detail()
            source = "chosen"
            clause, args = "1", []
        writer = csv.writer(fp, quoting=csv.QUOTE_ALL)
        fp.write("\ufeff")
        columns = policy.get("exportColumns", range(len(HEADERS)))
        writer.writerow(HEADERS[i] for i in columns)
        count = 0
        for row in self.db.execute(
            "SELECT * FROM " + source + " WHERE " + clause + " ORDER BY t,rid", args
        ):
            r = dict(row)
            m = r["model"]
            price = ""
            rate = self.prices.at(m, r["t"])
            if rate is not None:
                inp, read, out = rate
                mult = 2 if self.cfg["speed"] and r["priority"] else 1
                ordinary = r["i"] - r["c"] - r["w"]
                units = ordinary + r["w"] * (2.5 if self.cfg["write12"] else 1.25)
                cost = (
                    (
                        r["factor"] * (inp * units + read * r["c"])
                        + out * r["o"] * r["output_factor"]
                    )
                    * mult
                    / 1e6
                )
                price = f"{cost:.8f}"
            account = r["account"]
            anon = self.cfg["anonymousExport"] or policy["anonymousExport"]
            private = self.cfg["hideNames"] or policy["hideNames"] or anon
            label = (
                "未知账号" if account == "anonymous" else "账号 " + account[:8].upper()
            )
            values = [
                datetime.fromtimestamp(r["t"] / 1000).strftime(
                    "%Y-%m-%d" if anon else "%Y-%m-%d %H:%M:%S"
                ),
                "" if private else r["path"],
                "" if anon else r["id"],
                "" if anon else r["parent"],
                "" if anon else r["turn"],
                r["kind"],
                "" if anon else r["provider"],
                "其他模型" if anon and m not in RATES else m,
                "" if anon else r["effort"],
                "" if anon else r["tier"],
                r["i"],
                r["c"],
                r["w"],
                r["i"] - r["c"],
                r["o"],
                r["q"],
                r["i"] + r["o"],
                price,
                "累计差分" if r["derived"] else "单次用量",
                "" if private else label,
                BILLS[r["billing"]],
            ]
            writer.writerow(safe(values[i]) for i in columns)
            count += 1
            if preview and count == 3:
                break
        return count
