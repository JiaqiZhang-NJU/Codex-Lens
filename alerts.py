"""Persistent, account-specific alerts. A quiet interval defers a still-relevant warning."""

from datetime import datetime
import json
import hashlib
from pace import HOUR, TOLERANCE


def quiet(hours, now):
    a, b = hours
    clock = datetime.fromtimestamp(now / 1000).strftime("%H:%M")
    return (a <= clock < b) if a <= b else (clock >= a or clock < b)


def messages(q, w, cfg, now):
    if (
        w.get("invalid")
        or now >= w["reset"]
        or not 0 <= now - w.get("time", q["time"]) <= HOUR
    ):
        return []
    left = round(100 - w["used"], 4)
    notices = [
        (f"low-{t:g}", f"剩余 {left:g}%（阈值 {t:g}%）")
        for t in cfg["thresholds"]
        if left <= t
    ]
    if cfg["early"] and left and w["end"] and now < w["end"] < w["reset"]:
        risk = w.get("validation", {}).get("probability")
        detail = f"（同档历史风险 {risk:g}%）" if risk is not None else ""
        notices.append(("early", "预计重置前耗尽" + detail))
    burst = cfg["burst"]
    if burst and w.get("lastHour", 0) >= burst:
        notices.append((f"fast-{burst:g}", "近一小时消耗已达 " + f"{burst:g} 个百分点"))
    return notices


class Alerts:
    def __init__(self, folder):
        self.path = folder / "alerts.json"
        self.last = None
        try:
            raw = json.loads(self.path.read_bytes())
            self.sent = {k: v for k, v in raw.items() if isinstance(v, int)}
        except (ValueError, OSError, AttributeError):
            self.sent = {}

    def check(self, quotas, cfg, now, scoped=()):
        if not cfg["alerts"] or quiet(cfg["quiet"], now):
            return ""
        sent = {k: v for k, v in self.sent.items() if v + TOLERANCE > now}
        lines = []
        for q in quotas:
            for w in q["windows"]:
                warnings = []
                key = [q["account"], q["plan"], w["minutes"]]
                for code, label in messages(q, w, cfg, now):
                    k = hashlib.sha256(json.dumps([key, code]).encode()).hexdigest()[
                        :24
                    ]
                    if abs(sent.get(k, 0) - w["reset"]) <= TOLERANCE:
                        continue
                    sent[k] = w["reset"]
                    # If a jump crossed several thresholds, only announce the lowest.
                    if code.startswith("low-"):
                        warnings = [label]
                    else:
                        warnings.append(label)
                if warnings:
                    m = w["minutes"]
                    name = (
                        "每周"
                        if m == 10080
                        else (f"{m // 60} 小时" if m % 60 == 0 else f"{m} 分钟")
                    )
                    prefix = (
                        (q["account"][:6].upper() or "未知账号") + " · "
                        if len(quotas) > 1 and not cfg.get("privateMode")
                        else ""
                    )
                    lines.append(prefix + name + "额度" + "，" + "，".join(warnings))
        # One alert for each crossed measure, scope, threshold and budget period.
        for row in scoped:
            hits = []
            for field in row["exceeded"]:
                identity = [row["kind"], row["key"], field, row["limits"][field]]
                key = (
                    "limit-"
                    + hashlib.sha256(json.dumps(identity).encode()).hexdigest()[:24]
                )
                if sent.get(key) == row["expires"]:
                    continue
                sent[key] = row["expires"]
                hits.append("Token" if field == "tokens" else "API 等值")
            if hits:
                scope = "项目本月" if row["kind"] == "project" else "任务累计"
                lines.append(
                    scope + "的" + "、".join(hits) + "达到预算，请查看费用分析"
                )
        if sent != self.sent:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(sent), encoding="utf8")
            tmp.replace(self.path)
            self.sent = sent
        if lines:
            self.last = {"at": now, "message": " / ".join(dict.fromkeys(lines))}
            return self.last["message"]
        return ""
