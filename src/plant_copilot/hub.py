"""The management views: innovation portfolio, executive summary and the demo reset.

Every money figure is computed here from the assumptions written next to it in
data/portfolio.json (people, hours, rate, adoption) or measured on the simulated
plant (the pump's extra energy). Nothing is typed in as a result.
"""

from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

from . import analytics as an
from . import config

STAGE_HE = {"idea": "רעיון", "poc": "POC", "pilot": "פיילוט", "validation": "אימות", "rollout": "הטמעה"}


def _portfolio_raw() -> dict:
    return json.loads((config.ROOT / "data" / "portfolio.json").read_text(encoding="utf-8"))


def _value(item: dict, weeks: int, con) -> tuple[float | None, float | None, str]:
    """(value in ILS a year, hours a year, how it was computed)."""
    b = item["basis"]
    if b["type"] == "hours":
        hours = b["people"] * b["hours_per_week"] * weeks * b["adoption"]
        return hours * b["rate_ils"], hours, (f"{b['people']} אנשים × {b['hours_per_week']} שעות בשבוע × {weeks} שבועות × "
                                              f"{round(b['adoption'] * 100)}% אימוץ × ₪{b['rate_ils']} לשעה")
    if b["type"] == "energy_measured":
        f = next((x for x in an.anomalies(con, days=30)["findings"] if x["kind"] == "pump_efficiency"), None)
        if not f:
            return None, None, "אין כרגע משאבה חריגה במתקן המדומה"
        m = f["cost_estimate"]["ils_per_month"]
        return m * 12, None, f"נמדד על המתקן המדומה: אנרגיה עודפת של משאבה {f['train']}, ₪{m:,.0f} בחודש × 12 (תעריף לדוגמה)"
    if b["type"] == "avoided_outage":
        from .decisions import _value_m3
        from .simulator import DESIGN_PERM

        m3 = b["hours_per_year"] * b["trains"] * DESIGN_PERM
        return m3 * _value_m3(), None, (f"{b['hours_per_year']} שעות השבתה שנמנעות בשנה × {b['trains']} קווים × "
                                        f"{round(DESIGN_PERM)} קוב לשעה × ₪{_value_m3()} לקוב (לדוגמה)")
    return None, None, b.get("why", "לא מוערך")


IDEAS = lambda: Path(config.DATA_DIR) / "ideas.json"  # noqa: E731
SCORE_HE = {"feasibility": "היתכנות", "data_readiness": "מוכנות נתונים", "security_risk": "סיכון אבטחה", "effort": "מאמץ"}
DEPTS = ["תפעול", "אחזקה", "הנדסה", "רכש", "משפטי", "כספים", "סביבה", "בטיחות", "משאבי אנוש"]


def ideas() -> list[dict]:
    try:
        return json.loads(IDEAS().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def add_idea(d: dict, who: str) -> dict:
    """A new idea joins the portfolio at stage 'idea'. Its value uses the same hours formula as every
    other item, and only if the person gave the hours; otherwise it stays 'not estimated'."""
    name = str(d.get("name", "")).strip()
    if not 3 <= len(name) <= 80:
        raise ValueError("שם היוזמה: 3 עד 80 תווים")
    if d.get("dept") not in DEPTS:
        raise ValueError("מחלקה לא מוכרת")
    problem = str(d.get("problem", "")).strip()
    if not 5 <= len(problem) <= 300:
        raise ValueError("תיאור הבעיה: 5 עד 300 תווים")
    sc = {}
    for k in ("feasibility", "data_readiness", "security_risk", "effort"):
        v = int(d.get(k, 3))
        if not 1 <= v <= 5:
            raise ValueError(f"{SCORE_HE[k]}: ציון בין 1 ל-5")
        sc[k] = v
    basis = {"type": "none", "why": "לא הוזנו שעות, ולכן לא מוערך"}
    if d.get("people") and d.get("hours_per_week"):
        people, hpw = float(d["people"]), float(d["hours_per_week"])
        rate, adoption = float(d.get("rate_ils") or 180), float(d.get("adoption_pct") or 60) / 100
        if not (0 < people <= 1000 and 0 < hpw <= 40 and 50 <= rate <= 2000 and 0 < adoption <= 1):
            raise ValueError("ערכי השעות מחוץ לטווח סביר")
        basis = {"type": "hours", "people": people, "hours_per_week": hpw, "rate_ils": rate, "adoption": adoption}
    all_ = ideas()
    item = {"id": f"idea-{len(all_) + 1}", "name": name, "dept": d["dept"], "owner": str(d.get("owner") or who)[:40],
            "problem": problem, "stage": "idea", "basis": basis, **sc, "demo": None,
            "submitted_by": who, "submitted": time.strftime("%Y-%m-%dT%H:%M")}
    all_.append(item)
    IDEAS().parent.mkdir(parents=True, exist_ok=True)
    IDEAS().write_text(json.dumps(all_, ensure_ascii=False, indent=1), encoding="utf-8")
    return item


STAGE_FILE = lambda: Path(config.DATA_DIR) / "portfolio_stage.json"  # noqa: E731
STAGES = list(STAGE_HE)


def _stage_moves() -> dict:
    try:
        return json.loads(STAGE_FILE().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def move_stage(item_id: str, step: int, who: str) -> dict:
    """Move an initiative one stage forward or back. Kept in its own file, so the written portfolio stays as it was."""
    if step not in (1, -1):
        raise ValueError("step must be 1 or -1")
    raw = _portfolio_raw()["items"] + ideas()
    item = next((x for x in raw if x["id"] == item_id), None)
    if not item:
        raise KeyError(item_id)
    moves = _stage_moves()
    cur = moves.get(item_id, {}).get("stage", item["stage"])
    i = STAGES.index(cur) + step
    if not 0 <= i < len(STAGES):
        raise ValueError("אין שלב נוסף בכיוון הזה")
    moves[item_id] = {"stage": STAGES[i], "by": who, "at": time.strftime("%Y-%m-%dT%H:%M"), "from": cur}
    STAGE_FILE().write_text(json.dumps(moves, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"id": item_id, "stage": STAGES[i], "stage_he": STAGE_HE[STAGES[i]], "from_he": STAGE_HE[cur]}


def portfolio(con) -> dict:
    raw = _portfolio_raw()
    moves = _stage_moves()
    raw["items"] = [x | ({"stage": moves[x["id"]]["stage"], "moved": moves[x["id"]]} if x["id"] in moves else {}) for x in raw["items"]]
    weeks = raw["weeks_per_year"]
    items = []
    for it in raw["items"] + [x | ({"stage": moves[x["id"]]["stage"], "moved": moves[x["id"]]} if x["id"] in moves else {}) for x in ideas()]:
        v, h, how = _value(it, weeks, con)
        items.append({**{k: it[k] for k in ("id", "name", "dept", "owner", "problem", "stage", "feasibility",
                                            "data_readiness", "security_risk", "effort", "demo")},
                      "stage_he": STAGE_HE[it["stage"]], "value_ils": round(v, -3) if v else None,
                      "hours_year": round(h) if h else None, "value_basis": how,
                      "submitted_by": it.get("submitted_by"), "moved": it.get("moved"),
                      "basis_type": it["basis"]["type"]})
    top = max((x["value_ils"] or 0) for x in items) or 1
    for x in items:  # one written formula, shown on the screen
        x["priority"] = round(100 * (0.35 * (x["value_ils"] or 0) / top + 0.25 * x["feasibility"] / 5
                                     + 0.20 * x["data_readiness"] / 5 + 0.10 * (6 - x["security_risk"]) / 5
                                     + 0.10 * (6 - x["effort"]) / 5))
    items.sort(key=lambda x: -x["priority"])
    return {"items": items, "note": raw["_note"],
            "formula": "עדיפות = 35% ערך יחסי + 25% היתכנות + 20% מוכנות נתונים + 10% סיכון אבטחה נמוך + 10% מאמץ נמוך",
            "depts": DEPTS}


def executive(con, decisions_view: dict, ops: dict, feed: list[dict]) -> dict:
    pf = portfolio(con)
    items = pf["items"]
    value = sum(x["value_ils"] or 0 for x in items)
    hours = sum(x["hours_year"] or 0 for x in items)
    stages: dict = {}
    depts: dict = {}
    for x in items:
        stages[x["stage_he"]] = stages.get(x["stage_he"], 0) + 1
        depts[x["dept"]] = depts.get(x["dept"], 0) + (x["value_ils"] or 0)
    prod = an.production_summary(con, days=7)
    pend = decisions_view["decisions"]
    q = quality()
    # insights: what the deterministic analytics found, plus what the agents did
    ins = []
    for f in an.anomalies(con, days=30)["findings"][:3]:
        ins.append({"kind": "alert" if f["severity"] == "high" else "info", "title": f["title"] + (f" · קו {f['train']}" if f["train"] != "*" else ""),
                    "body": f["evidence"][:150], "when": f.get("since"), "view": "maint" if f["kind"] == "pump_efficiency" else "ops"})
    for e in feed:
        if e.get("status") != "running":
            ins.append({"kind": "agent", "title": e["title"], "body": (e.get("body") or "")[:150], "when": e.get("sim_time"), "view": "agents"})
    # forecast of cumulative value over 12 months, from each initiative's stage (illustration, not a measurement)
    start = {"rollout": 0, "validation": 1, "pilot": 2, "poc": 5, "idea": 9}
    forecast = [round(sum((x["value_ils"] or 0) / 12 * max(0, m - start[next(k for k, v in STAGE_HE.items() if v == x["stage_he"])])
                          for x in items)) for m in range(13)]
    road = [{"name": x["name"], "stage": x["stage_he"],
             "start": start[next(k for k, v in STAGE_HE.items() if v == x["stage_he"])]} for x in items]
    return {
        "kpis": [
            {"key": "value", "label": "ערך שנתי מוערך, כל התיק", "value": value, "unit": "ils", "note": "סכום ההנחות בתיק, לא חיסכון שנמדד", "view": "portfolio"},
            {"key": "init", "label": "יוזמות AI", "value": len(items), "unit": "", "note": f"{stages.get('פיילוט', 0)} בפיילוט · {stages.get('POC', 0)} ב-POC · {stages.get('רעיון', 0)} רעיונות", "view": "portfolio"},
            {"key": "pending", "label": "ממתינות להחלטת אדם", "value": len(pend), "unit": "", "note": "החלטות, הזמנות והמלצות פתוחות", "view": "approvals"},
            {"key": "hours", "label": "שעות שמתפנות בשנה", "value": hours, "unit": "h", "note": "קיבולת, לא כסף בקופה", "view": "roi"},
            {"key": "cost", "label": "עלות AI היום", "value": ops.get("spent_today_usd"), "unit": "usd",
             "note": f"מתוך תקרה של ${ops.get('daily_budget_usd')}. נמדד מהטוקנים", "view": "gov"},
            {"key": "quality", "label": "איכות העוזר, הריצה החלשה", "value": q.get("worst_pass_pct"), "unit": "%",
             "note": f"{q.get('scenarios')} תרחישים × 3 ריצות · שער: {q.get('decision')}", "view": "gov"},
        ],
        "stages": stages, "depts": depts, "quality": q, "forecast": forecast, "road": road,
        "availability_pct": prod.get("availability_pct"),
        "pending": [{"id": d["id"], "title": d["title"], "kind": d["kind"], "urgency": d["urgency"]} for d in pend][:6],
        "insights": ins[:5],
    }


def quality() -> dict:
    """The latest measured results: the assistant eval, the blind test and the agents' writing."""
    root = config.ROOT / "evals"
    out: dict = {}
    try:
        ev = json.loads((root / "results.json").read_text(encoding="utf-8"))
        out.update(worst_pass_pct=round(100 * min(ev.get("pass_rates", [ev["pass_rate"]]))), decision=ev["decision"],
                   scenarios=len(ev["results"]), grounding_pct=ev["grounding"]["rate_pct"], p95_s=ev.get("p95_seconds"),
                   avg_cost_usd=(ev.get("routing") or {}).get("avg_cost_per_question_usd"), ran_at=ev.get("ran_at"))
    except Exception:
        pass
    try:
        bl = json.loads((root / "blind_test.json").read_text(encoding="utf-8"))
        out.update(blind=f"{bl['detected']}/{bl['runs']}", blind_false_alarms=bl["false_alarms_per_30_days"])
    except Exception:
        pass
    try:
        ag = json.loads((root / "agent_eval.json").read_text(encoding="utf-8"))
        gw = ag["grounded_writing"]
        out.update(agents_grounded_pct=round(100 * sum(v["grounded"] for v in gw.values()) / max(1, sum(v["runs"] for v in gw.values()))),
                   decision_violations=ag["decision_replay"]["violations"], decision_points=ag["decision_replay"]["points"])
    except Exception:
        pass
    return out


RESET_HOOKS: list = []  # callables(keep: Path), run at the end of a demo reset


def reset_demo() -> dict:
    """Back to a clean demo: work orders, the agents' feed and the demo CMMS outbox. The audit log
    is never reset: it is append-only on purpose, and the reset itself is written to it."""
    from . import agents, workorders

    stamp = time.strftime("%Y%m%d-%H%M%S")
    keep = Path(config.DATA_DIR) / "_reset" / stamp
    keep.mkdir(parents=True, exist_ok=True)
    for name in ("agent_feed.jsonl", "cmms_outbox.jsonl", "ideas.json", "portfolio_stage.json", "automation_state.json"):
        p = Path(config.DATA_DIR) / name
        if p.exists():
            shutil.copy2(p, keep / name)
            p.write_text({"ideas.json": "[]", "portfolio_stage.json": "{}", "automation_state.json": "{}"}.get(name, ""), encoding="utf-8")
    con = workorders._db()
    rows = [dict(r) for r in con.execute("SELECT * FROM work_orders")]
    (keep / "work_orders.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    con.execute("DELETE FROM work_orders")
    con.execute("DELETE FROM sqlite_sequence WHERE name='work_orders'")
    con.commit()
    con.close()
    from . import approvals

    other = approvals.reset(keep=keep)
    with agents._lock:
        agents.FEED.clear()
        agents.STATE.update(last_brief=None, last_draft_check=None)
    for hook in RESET_HOOKS:  # plug-in screens clear their own demo state (they get the backup folder)
        hook(keep)
    return {"orders_removed": len(rows), "approvals_removed": other, "kept_in": str(keep)}


# ---------------------------------------------------------------- ROI calculator (tested in tests/test_plant.py)
ROI_DEFAULTS = {"employees": 40, "hours_per_month": 6, "hourly_cost": 180, "adoption_pct": 60, "development": 250000,
                "model_per_month": 1500, "infra_per_month": 2000, "maintenance_per_month": 3000}
SCENARIOS = {"conservative": {"hours": 0.6, "adoption": 0.75, "he": "שמרני"},
             "baseline": {"hours": 1.0, "adoption": 1.0, "he": "בסיס"},
             "optimistic": {"hours": 1.3, "adoption": 1.15, "he": "אופטימי"}}


def roi(params: dict | None = None, scenario: str = "baseline") -> dict:
    """Recovered capacity and its value against the full cost. Capacity is not cash: the page says so."""
    p = {**ROI_DEFAULTS, **{k: float(v) for k, v in (params or {}).items() if k in ROI_DEFAULTS}}
    for k, v in p.items():
        if v < 0:
            raise ValueError(f"{k} cannot be negative")
    sc = SCENARIOS[scenario]
    adoption = min(100.0, p["adoption_pct"] * sc["adoption"]) / 100
    hours = p["employees"] * p["hours_per_month"] * sc["hours"] * 12 * adoption
    value = hours * p["hourly_cost"]
    annual = 12 * (p["model_per_month"] + p["infra_per_month"] + p["maintenance_per_month"])
    first = value - p["development"] - annual
    recurring = value - annual
    cost_y1 = p["development"] + annual
    payback = (0.0 if p["development"] == 0 else p["development"] / (recurring / 12)) if recurring > 0 else None
    return {"scenario": scenario, "scenario_he": sc["he"], "inputs": p, "hours_per_year": round(hours),
            "capacity_value": round(value), "annual_costs": round(annual), "first_year_net": round(first),
            "recurring_net": round(recurring), "roi_first_year_pct": round(100 * first / cost_y1, 1) if cost_y1 else None,
            "payback_months": round(payback, 1) if payback is not None else None,
            "three_year_net": round(3 * value - p["development"] - 3 * annual),
            "cumulative": [round(-p["development"] + m * recurring / 12) for m in range(37)],
            "note": "שעות שמתפנות הן קיבולת. הן הופכות לכסף רק אם משתמשים בהן לעבודה אחרת או נמנעים מגיוס."}


# ---------------------------------------------------------------- energy calculator (tested in tests/test_plant.py)
def energy(flow_m3_h: float, hours_per_day: float, sec_kwh_m3: float, sec_target: float, price_ils_kwh: float) -> dict:
    """Deterministic: production, energy and cost a year, and what a lower specific energy is worth."""
    for k, v in {"flow_m3_h": flow_m3_h, "hours_per_day": hours_per_day, "sec_kwh_m3": sec_kwh_m3,
                 "sec_target": sec_target, "price_ils_kwh": price_ils_kwh}.items():
        if v < 0:
            raise ValueError(f"{k} cannot be negative")
    if hours_per_day > 24:
        raise ValueError("hours_per_day cannot exceed 24")
    m3 = flow_m3_h * hours_per_day * 365
    kwh = m3 * sec_kwh_m3
    cost = kwh * price_ils_kwh
    saved_kwh = m3 * max(0.0, sec_kwh_m3 - sec_target)
    return {"m3_year": round(m3), "kwh_year": round(kwh), "cost_year_ils": round(cost),
            "cost_per_m3_ils": round(sec_kwh_m3 * price_ils_kwh, 3),
            "saving_kwh_year": round(saved_kwh), "saving_ils_year": round(saved_kwh * price_ils_kwh),
            "per_1pct_ils_year": round(cost / 100),
            "note": "חישוב ישיר: ספיקה × שעות × 365 × אנרגיה סגולית × תעריף. בלי מודל ובלי הנחות נסתרות."}
