"""Decision support: the open decisions of the day, each as options with their numbers.

Every number comes from the analytics in code (forecasts, pump model, permit,
concession), never from a model. Money figures use the example tariff and the
example value of a cubic metre in data/permit.json, and say so.

The three decisions:
  - when to clean (CIP) a train: early, on the forecast, or later;
  - what to do about a pump that uses too much energy: now, inside the next
    clean of the same train, or wait for it to fail;
  - work orders waiting for an engineer.
"""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta

from . import analytics as an
from . import config

DAY_M3 = None  # filled lazily from the simulator design (180 m3/h per train)


def _design():
    from .simulator import CIP_HOURS, DESIGN_PERM

    return CIP_HOURS, DESIGN_PERM


def _plant() -> dict:
    return an._permit()


def _value_m3() -> float:
    return float(_plant()["concession"].get("water_value_ils_per_m3", 2.5))


def _now(con) -> datetime:
    return datetime.fromisoformat(an.latest_ts(con))


def _sec_excess(con, train: str) -> dict:
    """How much more energy per m3 the train uses now than right after its last clean (fouling)."""
    start = an._segment_start(con, train)
    rs = an._running(con, train, since=start)
    if len(rs) < 72:
        return {"excess_pct": 0.0, "kwh_day": 0.0, "age_days": 0.0}
    sec = [r["power_kw"] / r["perm_flow"] for r in rs if r["perm_flow"]]
    base, now = statistics.median(sec[:48]), statistics.mean(sec[-24:])
    kwh_day = statistics.mean(r["power_kw"] for r in rs[-24:]) * 24
    age = (datetime.fromisoformat(rs[-1]["ts"]) - datetime.fromisoformat(rs[0]["ts"])).total_seconds() / 86400
    return {"excess_pct": max(0.0, 100 * (now / base - 1)), "kwh_day": kwh_day, "age_days": max(age, 1.0)}


def _overlaps(day: datetime, window: list[str] | None, pad_days: int = 1) -> bool:
    if not window:
        return False
    a0 = datetime.fromisoformat(window[0]) - timedelta(days=pad_days)
    a1 = datetime.fromisoformat(window[1]) + timedelta(days=pad_days)
    return a0 <= day <= a1


def _week_avg(cips_in_week: int) -> float:
    cip_h, perm = _design()
    return (7 * 2 * 24 * perm - cips_in_week * cip_h * perm) / 7


def cip_option(con, train: str, days: float, f: dict | None = None, other: dict | None = None,
               sec: dict | None = None) -> dict:
    """One CIP date for `train`, `days` from now: what it costs and what it risks."""
    f = f or an.fouling_forecast(con, train)
    other = other or an.fouling_forecast(con, "B" if train == "A" else "A")
    sec = sec or _sec_excess(con, train)
    cip_h, perm = _design()
    now = _now(con)
    when = now + timedelta(days=days)
    # fouling energy keeps growing until the clean; grows about linearly from zero at the last clean
    ex = sec["excess_pct"] / 100
    extra_kwh = sec["kwh_day"] * ex * (days + days * days / (2 * sec["age_days"])) / (1 + ex) if ex else 0.0
    energy_ils = extra_kwh * config.ENERGY_TARIFF_ILS_KWH
    npf_at = f.get("npf_change_pct", 0) + f.get("npf_trend_pct_per_day", 0) * days
    dp_at = f.get("dp_change_pct", 0) + f.get("dp_trend_pct_per_day", 0) * days
    lim = f.get("limits", {"npf_drop_pct": 10, "dp_rise_pct": 15})
    past = npf_at < -lim["npf_drop_pct"] - 0.3 or dp_at > lim["dp_rise_pct"] + 0.3  # the forecast day itself is on the limit
    # same rule as concession_status: two cleans less than 2 days apart
    clash = bool(other.get("cip_due")) and abs((when - datetime.fromisoformat(other["cip_due"])).days) < 2
    committed = _plant()["concession"]["committed_m3_per_day"]
    week = _week_avg(2 if clash else 1)
    risks = []
    if past:
        risks.append("מעבר לסף הניקוי: לכלוך שנדבק לאורך זמן מתנקה פחות טוב")
    if clash:
        risks.append(f"פחות מיומיים מהניקוי הצפוי של קו {other.get('train')}: שני קווים בניקוי באותו שבוע")
    if f.get("days_to_cip") is not None and days < f["days_to_cip"] - 7:
        risks.append("ניקוי מוקדם: עוד מחזור כימיקלים ושחיקת ממברנה בלי צורך")
    # the usual way to time a clean: average cost per day of the whole cycle (clean + fouling energy) / cycle
    # length. Cleaning early spends the cleaning cost more often; late pays more energy per day.
    chem = float(_plant().get("maintenance", {}).get("cip_chemicals_ils", 0))
    cycle = sec["age_days"] + days
    k = sec["kwh_day"] * config.ENERGY_TARIFF_ILS_KWH * ex / (1 + ex) / sec["age_days"] if ex else 0.0
    per_day = (cip_h * perm * _value_m3() + chem + k * cycle * cycle / 2) / cycle
    return {
        "days": round(days, 1), "date": when.strftime("%d.%m"),
        "per_day_ils": round(per_day), "cycle_days": round(cycle, 1),
        "lost_m3": round(cip_h * perm), "lost_ils": round(cip_h * perm * _value_m3(), -2),
        "energy_ils_until": round(energy_ils, -1), "npf_at_pct": round(npf_at, 1), "dp_at_pct": round(dp_at, 1),
        "past_limit": past, "overlap": clash,
        "week_avg_pct_of_commitment": round(100 * week / committed, 1),
        "risks": risks,
    }


def cip_decision(con, train: str) -> dict | None:
    f = an.fouling_forecast(con, train)
    if f.get("status") != "ok":
        return None
    other = an.fouling_forecast(con, "B" if train == "A" else "A")
    sec = _sec_excess(con, train)
    due = f["days_to_cip"]
    if due > 45:  # too far to decide now
        return None
    choices = [("מוקדם", max(1.0, due - 5)), ("לפי החיזוי", max(0.5, due)), ("לדחות שבוע", due + 7)]
    opts = []
    for label, d in choices:
        o = cip_option(con, train, d, f, other, sec)
        o["label"] = label
        o["total_ils"] = round(o["lost_ils"] + o["energy_ils_until"], -1)
        opts.append(o)
    ok = [i for i, o in enumerate(opts) if not o["overlap"] and not o["past_limit"]]
    # the cheapest safe option per day of cycle; none safe means the train is at the limit: the earliest
    rec = (min(ok, key=lambda i: opts[i]["per_day_ils"]) if ok
           else min(range(len(opts)), key=lambda i: opts[i]["days"]))
    conf = {"high": "גבוה", "medium": "בינוני", "low": "נמוך"}[f["confidence"]]
    why = ((f"הקו כבר בסף הניקוי או קרוב מאוד אליו: לנקות בהקדם. " if not ok else "") +
           f"הספיקה המתוקנת ירדה ב-{abs(f['npf_change_pct'])}% מאז הניקוי, והמגמה מגיעה לסף בעוד {due} ימים. "
           f"כל יום עד הניקוי מוסיף אנרגיה ({sec['excess_pct']:.1f}% יותר לקוב מאשר אחרי הניקוי).")
    return {
        "id": f"cip_{train}", "kind": "cip", "train": train, "urgency": "high" if due < 10 or not ok else "medium",
        "title": f"מתי לנקות את קו {train}?",
        "why": why, "options": opts, "recommend": rec, "confidence": conf,
        "window": f.get("window"), "other_window": other.get("window"), "due_days": due,
        "sources": ["fouling_forecast", "concession_status", "kpi_trend"],
        "whatif": {"train": train, "min": 0,  # far enough to reach the other train's clean
                   "max": round(min(90, max(due + 14, (other.get("days_to_cip") or 0) + 4)))},
        "note": "ההשוואה: עלות ממוצעת ליום מחזור (ייצור שאבד בניקוי, כימיקלים ואנרגיה עודפת, חלקי אורך המחזור). "
                "ערך קוב, כימיקלים ותעריף לדוגמה. החלטה של מהנדס התפעול.",
    }


def pump_decision(con, finding: dict) -> dict:
    t = finding["train"]
    c = finding.get("cost_estimate") or {}
    per_day = (c.get("ils_per_month") or 0) / 30
    maint = _plant().get("maintenance", {})
    hrs = maint.get("pump_inspection_hours", 8)
    _, perm = _design()
    f = an.fouling_forecast(con, t)
    days_to_cip = f.get("days_to_cip") if f.get("status") == "ok" else None
    # is it getting worse? slope of the daily power/model ratio over the last week
    ratio = an._rolling_ratio(con, t, (_now(con) - timedelta(days=10)).isoformat(timespec="minutes"))
    trend = None
    if len(ratio) >= 5:
        ys = [100 * (v - 1) for _, v in ratio[-7:]]
        trend = round(an._linfit(list(range(len(ys))), ys)[0] * 7, 1)
    lost_now = hrs * perm
    opts = [
        {"label": "עכשיו, בעצירה נפרדת", "days": 0, "lost_m3": round(lost_now),
         "lost_ils": round(lost_now * _value_m3(), -2), "energy_ils_until": 0, "risks": [f"עצירה של {hrs} שעות בקו {t}"]},
    ]
    if days_to_cip is not None:
        opts.append({"label": f"בתוך הניקוי הבא של קו {t}", "days": days_to_cip, "lost_m3": 0, "lost_ils": 0,
                     "energy_ils_until": round(per_day * days_to_cip, -1),
                     "risks": ([f"מחמיר: {trend:+.1f}% בשבוע"] if trend and trend > 0.3 else [])})
    # what waiting risks: the cost if the pump does fail (outage + repair). Not an expected value:
    # the chance of failure needs the pump's own failure history, which a pilot would collect.
    out_h = maint.get("unplanned_outage_hours", 48)
    fail_m3 = out_h * perm
    opts.append({"label": "לחכות לתקלה", "days": None, "lost_m3": None, "lost_ils": None, "energy_ils_until": None,
                 "if_fails_m3": round(fail_m3), "if_fails_ils": round(fail_m3 * _value_m3() + maint.get("failure_repair_ils", 0), -3),
                 "risks": [f"אם תיכשל: השבתה של כ-{out_h} שעות ותיקון. הסיכוי לא ידוע בלי היסטוריית תקלות"]})
    for o in opts:
        if o.get("lost_ils") is not None:
            o["total_ils"] = round((o["lost_ils"] or 0) + (o["energy_ils_until"] or 0), -1)
    total = [o.get("total_ils", float("inf")) for o in opts]
    rec = min(range(len(opts)), key=lambda i: total[i])
    return {
        "id": f"pump_{t}", "kind": "pump", "train": t, "urgency": finding["severity"],
        "title": f"מה עושים עם משאבת הלחץ הגבוה בקו {t}?",
        "why": f"{finding['evidence']}. בתעריף לדוגמה זה כ-₪{round(per_day):,} ליום.",
        "options": opts, "recommend": rec, "confidence": "בינוני",
        "trend_pct_per_week": trend, "sources": ["anomalies", "fouling_forecast", "pump_model"],
        "note": f"זמן בדיקה ({hrs} שעות), ערך קוב, זמן השבתה ועלות תיקון: לדוגמה. ההמלצה משווה ייצור שאבד מול אנרגיה עודפת; "
                "האפשרות 'לחכות לתקלה' לא נבחרת אף פעם בגלל הסיכון, גם כשהסיכוי לא ידוע.",
    }


def pending_decisions(orders: list[dict], now: datetime) -> list[dict]:
    maint = _plant().get("maintenance", {})
    out = []
    for o in orders:
        if o["status"] != "PENDING":
            continue
        rv = o.get("review") or {}
        out.append({
            "id": f"wo_{o['id']}", "kind": "approval", "order_id": o["id"], "train": o["train"],
            "urgency": o["priority"], "title": f"הזמנה #{o['id']} ממתינה לאישור מהנדס",
            "why": o["title"], "details": o["details"], "proposed_by": o.get("proposed_by") or o["source"],
            "review": rv, "sla_hours": maint.get("supplier_response_hours"), "sla_clause": maint.get("supplier_clause"),
            "options": [], "recommend": None, "sources": ["workorders", "wo_critic"],
        })
    return out


def all_decisions(con, orders: list[dict]) -> dict:
    out = []
    for f in an.anomalies(con, days=30)["findings"]:
        if f["kind"] == "pump_efficiency":
            out.append(pump_decision(con, f))
    for t in ("A", "B"):
        d = cip_decision(con, t)
        if d:
            out.append(d)
    out += pending_decisions(orders, _now(con))
    rank = {"high": 0, "medium": 1, "low": 2}
    out.sort(key=lambda d: (d["kind"] != "approval", rank.get(d["urgency"], 1)))
    return {"as_of": an.latest_ts(con), "count": len(out), "decisions": out,
            "note": "כל מספר מחושב בקוד מהנתונים. כסף לפי תעריף וערך קוב לדוגמה."}
