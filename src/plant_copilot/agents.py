"""Three agents that run by themselves on plant time. None of them can change the plant.

  shift_briefer   06:00 plant time    reads status, anomalies, forecasts, permit and open
                                      orders; Haiku writes a 4-line briefing from those facts
                                      only (numbers checked; template if Claude is off)
  wo_drafter      every 6 plant hours a high-severity anomaly that has lasted a day and has no
                                      open order -> drafts a work order with evidence, cost
                                      per day and the recommended option
  wo_critic       every new order     second opinion before an engineer sees it: duplicate,
                                      still in the data, numbers match the tools, no clash
                                      with a clean, AI not switched off, approver separation

Every read goes through tools.call, so it lands in the signed audit log under
"agent:<name>". The drafter can only create a PENDING proposal; approving stays
with an engineer who is not the proposer.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import deque
from datetime import datetime, timedelta

from . import config, guard, tools, workorders

FEED: deque = deque(maxlen=60)
_lock = threading.Lock()
STATE = {"last_brief": None, "last_draft_check": None, "seq": 0}
FEED_FILE = lambda: config.DATA_DIR / "agent_feed.jsonl"  # noqa: E731

ROSTER = [
    {"id": "shift_briefer", "name": "סוכן תדריך משמרת", "trigger": "כל יום ב-06:00 (זמן המתקן)",
     "does": "קורא מצב, חריגות, חיזויים, היתר והזמנות פתוחות, וכותב תדריך של 4 שורות",
     "human": "ראש המשמרת קורא", "model": "Haiku, ובלעדיו תבנית קבועה", "kind": "llm",
     "kind_he": "מודל כותב, קוד בודק את המספרים"},
    {"id": "wo_drafter", "name": "סוכן הזמנות עבודה", "trigger": "כל 6 שעות: חריגה חמורה שנמשכת יום, בלי הזמנה פתוחה",
     "does": "מכין טיוטת הזמנה עם ראיה, עלות ליום, האפשרות המומלצת ונימוק", "human": "מהנדס אחר מאשר או דוחה",
     "model": "מתי לפתוח: קוד. הנימוק: Haiku", "kind": "llm", "kind_he": "קוד מחליט מתי, מודל מנסח למה"},
    {"id": "wo_critic", "name": "סוכן מבקר", "trigger": "על כל הזמנה חדשה",
     "does": "בודק כפילות, שהחריגה עדיין בנתונים, שהמספרים תואמים לכלים ושאין התנגשות עם ניקוי",
     "human": "המאשר רואה את הבדיקות לפני שהוא מחליט", "model": "קוד בלבד", "kind": "deterministic",
     "kind_he": "דטרמיניסטי בכוונה: הוא בודק את עבודת המודל, ולכן הוא לא מודל"},
]
KIND_OF = {"pump_efficiency": "pump_inspection", "sensor_drift": "sensor_calibration", "intake_event": "pretreatment_check"}


# ---------------------------------------------------------------- feed
def _event(agent: str, title: str, body: str = "", status: str = "done", sim: str | None = None, **extra) -> dict:
    with _lock:
        STATE["seq"] += 1
        ev = {"seq": STATE["seq"], "agent": agent, "title": title, "body": body, "status": status,
              "sim_time": sim, "wall": time.strftime("%H:%M:%S"), **extra}
        FEED.appendleft(ev)
    _save(ev)
    return ev


def _update(ev: dict, **kw) -> None:
    with _lock:
        ev.update(kw)
    _save(ev)


def _save(ev: dict) -> None:
    try:
        with FEED_FILE().open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False, default=str) + "\n")
    except OSError:
        pass


def restore_feed() -> int:
    """Reload the feed from its file after a restart: the last version of each event, newest first."""
    try:
        lines = FEED_FILE().read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0
    last: dict = {}
    for ln in lines:
        try:
            ev = json.loads(ln)
            last[ev["seq"]] = ev
        except (ValueError, KeyError):
            continue
    with _lock:
        FEED.clear()
        for s in sorted(last)[-FEED.maxlen:]:
            FEED.appendleft(last[s])
        STATE["seq"] = max(last, default=0)
    return len(last)


def feed(n: int = 30) -> list[dict]:
    with _lock:
        return [dict(e) for e in list(FEED)[:n]]


def _call(trace: list, name: str, **args):
    t0 = time.perf_counter()
    out = tools.call(name, args, caller=f"agent:{trace[0] if trace and isinstance(trace[0], str) else 'agent'}")
    trace.append({"tool": name, "ms": round((time.perf_counter() - t0) * 1000)})
    return out


def _tr(agent: str) -> list:
    return [agent]


def _steps(trace: list) -> list:
    return [s for s in trace if isinstance(s, dict)]


# ---------------------------------------------------------------- shift briefer
def _brief_facts(trace) -> dict:
    st = _call(trace, "plant_status")
    an = _call(trace, "anomalies", days=7)
    fa, fb = _call(trace, "fouling_forecast", train="A"), _call(trace, "fouling_forecast", train="B")
    pm = _call(trace, "permit_check")
    orders = workorders.list_orders("PENDING")
    fc = {f["train"]: (f.get("days_to_cip") if f.get("status") == "ok" else f.get("status")) for f in (fa, fb)}
    return {
        "trains": [{"train": t["train"], "status": t["status"], "npf_change_pct": t.get("npf_change_pct"),
                    "dp_change_pct": t.get("dp_change_pct")} for t in st["trains"]],
        "anomalies": [{"train": f["train"], "title": f["title"], "severity": f["severity"]} for f in an["findings"]],
        "days_to_cip": fc,
        "permit": {"status": pm["status"], "pct_of_limit": {t["train"]: t["pct_of_limit"] for t in pm["trains"]}},
        "pending_orders": [{"id": o["id"], "title": o["title"]} for o in orders],
    }


def _template(f: dict) -> list[str]:
    hi = [a for a in f["anomalies"] if a["severity"] == "high"]
    fc = " · ".join(f"קו {t}: {d} ימים" if isinstance(d, (int, float)) else f"קו {t}: {d}" for t, d in f["days_to_cip"].items())
    pct = " · ".join(f"{t}: {v}%" for t, v in f["permit"]["pct_of_limit"].items())
    return [
        f"דחוף: {hi[0]['title']} בקו {hi[0]['train']}." if hi else "אין חריגות חמורות.",
        f"ניקוי צפוי: {fc}.",
        f"היתר תמלחת: {pct} מהגבול.",
        ("הזמנה אחת ממתינה לאישור." if len(f["pending_orders"]) == 1 else f"{len(f['pending_orders'])} הזמנות ממתינות לאישור.")
        if f["pending_orders"] else "אין הזמנות שממתינות לאישור.",
    ]


_BRIEF_PROMPT = (
    "אתה כותב תדריך פתיחת משמרת למתקן התפלה. כתוב בדיוק 4 שורות קצרות בעברית, כל שורה משפט אחד: "
    "1) הדבר הכי דחוף, 2) ניקויים צפויים, 3) היתר ותמלחת, 4) מה מחכה להחלטה. "
    "השתמש רק במספרים שמופיעים בעובדות, כפי שהם. אל תוסיף מספרים, המלצות טכניות או שמות. "
    "כתוב 'קו A' ו'קו B' (לא מסלול), ו'ניקוי' ולא CIP. "
    "החזר רק את 4 השורות, בלי כותרת ובלי מספור.\n\nעובדות (JSON):\n")


def grounded_text(prompt: str, facts: dict, agent: str, min_lines: int = 1, max_lines: int = 4) -> dict:
    """Haiku writes from `facts` only. Any number not in the facts (or that fact rounded) rejects the text.
    Returns {"lines", "model", "cost_usd", "note"}; lines is None when the caller should use its template."""
    from .agent import cost_usd, get_client, numbers

    out = {"lines": None, "model": "תבנית", "cost_usd": 0.0, "note": ""}
    if os.environ.get("PLANT_AGENT_LLM", "1") != "1":
        return out
    if guard.killed():
        return out | {"note": "ה-AI מושבת, הוצגה התבנית"}
    if guard.over_budget():
        return out | {"note": "תקרת העלות היומית נוצלה, הוצגה התבנית"}
    try:
        small = os.environ.get("PLANT_SMALL_MODEL", "claude-haiku-5-5")
        t0 = time.perf_counter()
        resp = get_client().messages.create(
            model=small, max_tokens=600, thinking={"type": "disabled"},
            messages=[{"role": "user", "content": prompt + json.dumps(facts, ensure_ascii=False)}])
        text = "".join(b.text for b in resp.content if b.type == "text").strip()
        usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens,
                 "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        out["cost_usd"] = round(cost_usd(small, usage), 5)
        guard.log_ask({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": small, "cost_usd": out["cost_usd"],
                       "seconds": round(time.perf_counter() - t0, 1), "agent": agent})
        got = [re.sub(r"^\d[.)]\s*", "", x.strip(" -•*\t")) for x in text.splitlines() if x.strip()][:max_lines]
        allowed = [abs(x) for x in numbers(json.dumps(facts, ensure_ascii=False))] + [1.0, 2.0, 3.0, 4.0, 6.0]
        stray = [n for n in numbers("\n".join(got)) if not any(abs(abs(n) - a) <= 0.5 for a in allowed)]
        if len(got) >= min_lines and not stray:
            return out | {"lines": got, "model": small}
        return out | {"note": "Haiku הוסיף מספר שלא בעובדות, הוצגה התבנית" if stray else "תשובה קצרה מדי, הוצגה התבנית"}
    except Exception as e:
        return out | {"note": f"Claude לא זמין ({type(e).__name__}), הוצגה התבנית"}


_WHY_PROMPT = (
    "אתה מהנדס אחזקה. כתוב שני משפטים קצרים בעברית לטיוטת הזמנת עבודה: למה כדאי לטפל עכשיו, ומה לבדוק. "
    "השתמש רק בעובדות ובמספרים שמופיעים כאן, כפי שהם. אל תמציא מספרים, שמות או ספקים. "
    "החזר רק את שני המשפטים, כל אחד בשורה.\n\nעובדות (JSON):\n")


def _write_brief(ev: dict, facts: dict) -> None:
    from .agent import cost_usd, get_client, numbers

    lines, model, cost, note = _template(facts), "תבנית", 0.0, ""
    if os.environ.get("PLANT_AGENT_LLM", "1") == "1" and not guard.killed() and not guard.over_budget():
        try:
            small = os.environ.get("PLANT_SMALL_MODEL", "claude-haiku-5-5")
            t0 = time.perf_counter()
            resp = get_client().messages.create(
                model=small, max_tokens=600, thinking={"type": "disabled"},  # thinking alone used up 400 tokens
                messages=[{"role": "user", "content": _BRIEF_PROMPT + json.dumps(facts, ensure_ascii=False)}])
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            usage = {"input_tokens": resp.usage.input_tokens, "output_tokens": resp.usage.output_tokens,
                     "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
            cost = cost_usd(small, usage)
            guard.log_ask({"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "model": small, "cost_usd": round(cost, 5),
                           "seconds": round(time.perf_counter() - t0, 1), "agent": "shift_briefer"})
            got = [re.sub(r"^\d[.)]\s*", "", x.strip(" -•*\t")) for x in text.splitlines() if x.strip()][:4]
            allowed = [abs(x) for x in numbers(json.dumps(facts, ensure_ascii=False))] + [1.0, 2.0, 3.0, 4.0, 6.0]
            # a number must be one of the facts, or that fact rounded ("כ-82" for 82.2)
            stray = [n for n in numbers("\n".join(got)) if not any(abs(abs(n) - a) <= 0.5 for a in allowed)]
            if len(got) >= 3 and not stray:
                lines, model = got, small
            else:
                note = "Haiku הוסיף מספר שלא בעובדות, לכן הוצגה התבנית" if stray else "תשובה קצרה מדי, הוצגה התבנית"
        except Exception as e:
            note = f"Claude לא זמין ({type(e).__name__}), הוצגה התבנית"
    elif guard.over_budget():
        note = "תקרת העלות היומית נוצלה, הוצגה התבנית"
    elif guard.killed():
        note = "ה-AI מושבת, הוצגה התבנית"
    _update(ev, status="done", lines=lines, model=model, cost_usd=round(cost, 5), note=note,
            body=" ".join(lines))


def shift_brief(sim_time: str, threaded: bool = True) -> dict:
    trace = _tr("shift_briefer")
    facts = _brief_facts(trace)
    ev = _event("shift_briefer", f"תדריך משמרת · {datetime.fromisoformat(sim_time).strftime('%d.%m %H:%M')}", status="running",
                sim=sim_time, trace=_steps(trace), facts=facts)
    if threaded:
        threading.Thread(target=_write_brief, args=(ev, facts), daemon=True).start()
    else:
        _write_brief(ev, facts)
    return ev


# ---------------------------------------------------------------- work-order drafter
def draft_orders(sim_time: str) -> list[dict]:
    from . import decisions
    from .historian import open_ro

    trace = _tr("wo_drafter")
    an = _call(trace, "anomalies", days=30)
    now = datetime.fromisoformat(sim_time)
    made = []
    for f in an["findings"]:
        if f["severity"] != "high":
            continue
        if f.get("since") and now - datetime.fromisoformat(f["since"]) < timedelta(days=1):
            continue
        kind = KIND_OF.get(f["kind"], "other")
        dup = workorders.has_open(f["train"], kind)
        if dup:
            continue
        rec = ""
        if f["kind"] == "pump_efficiency":
            con = open_ro()
            try:
                d = decisions.pump_decision(con, f)
            finally:
                con.close()
            o = d["options"][d["recommend"]]
            rec = f" אפשרות מומלצת: {o['label']}."
        c = f.get("cost_estimate") or {}
        per_day = round((c.get("ils_per_month") or 0) / 30)
        maint = decisions._plant().get("maintenance", {})
        details = (f"{f['evidence']}. עלות אנרגיה עודפת: כ-₪{per_day} ליום (תעריף לדוגמה). "
                   f"{f['suggested_action']}{rec} זמן תגובת ספק לפי {maint.get('supplier_clause', 'החוזה')}: "
                   f"{maint.get('supplier_response_hours', 72)} שעות.")
        why = grounded_text(_WHY_PROMPT, {"finding": {k: f.get(k) for k in ("title", "train", "evidence", "impact",
                                                                             "suggested_action", "since")},
                                          "extra_energy_ils_per_day": per_day, "recommended_option": rec.strip(" .")},
                            "wo_drafter", min_lines=1, max_lines=2)
        if why["lines"]:
            details += " נימוק: " + " ".join(why["lines"])
        r = tools.call("propose_work_order",
                       {"train": f["train"], "kind": kind, "title": f["title"], "details": details[:1900],
                        "priority": "high"},
                       caller="agent:wo_drafter", actor="סוכן הזמנות", source="agent")
        trace.append({"tool": "propose_work_order", "ms": 0})
        ev = _event("wo_drafter", f"טיוטת הזמנה #{r['id']}: {f['title']} · קו {f['train']}",
                    (" ".join(why["lines"]) if why["lines"] else
                     f"החריגה נמשכת מאז {f['since']} ואין הזמנה פתוחה.") + " ההזמנה ממתינה לאישור מהנדס.", sim=sim_time,
                    trace=_steps(trace), order_id=r["id"], model=why["model"], cost_usd=why["cost_usd"], note=why["note"])
        made.append(ev)
        review_order(r["id"], sim_time)
    return made


# ---------------------------------------------------------------- critic
def _numbers(s: str) -> list[str]:
    out = [x.replace(",", "") for x in re.findall(r"\d[\d,]*(?:\.\d+)?", s)]
    return [x[:-2] if x.endswith(".0") else x for x in out]


def review_order(order_id: int, sim_time: str | None = None) -> dict:
    """Second opinion on one PENDING order. Stores the checks on the order itself."""
    o = next((x for x in workorders.list_orders() if x["id"] == order_id), None)
    if not o or o["status"] != "PENDING":
        return {}
    trace = _tr("wo_critic")
    an = _call(trace, "anomalies", days=30)
    want = {v: k for k, v in KIND_OF.items()}.get(o["kind"])
    match = next((f for f in an["findings"] if f["kind"] == want and f["train"] in (o["train"], "*")), None)
    checks = []
    dup = workorders.has_open(o["train"], o["kind"], exclude=o["id"])
    checks.append({"name": "אין הזמנה פתוחה כפולה", "ok": not dup,
                   "note": f"כבר פתוחה #{dup['id']}" if dup else ""})
    checks.append({"name": "החריגה עדיין קיימת בנתונים", "ok": bool(match) or o["kind"] in ("cip", "other"),
                   "note": "" if match else "לא נמצאה בחריגות של 30 הימים האחרונים"})
    if match:
        allowed = set(_numbers(json.dumps(match, ensure_ascii=False)))
        c = match.get("cost_estimate") or {}
        allowed |= {str(round((c.get("ils_per_month") or 0) / 30)), "72", "4.1", "2026"}
        from . import decisions
        allowed |= set(_numbers(json.dumps(decisions._plant(), ensure_ascii=False)))
        from .historian import open_ro

        con = open_ro()
        try:  # an order picked from a decision card quotes the decision engine's numbers
            allowed |= set(_numbers(json.dumps(decisions.all_decisions(con, [])["decisions"], ensure_ascii=False)))
        finally:
            con.close()
        # a date in the facts (2026-11-08) may be written as 8.11 or 08.11 in Hebrew text: same fact, not a stray number
        src = json.dumps(match, ensure_ascii=False) + json.dumps(decisions._plant(), ensure_ascii=False)
        for y, m, d in re.findall(r"(\d{4})-(\d{2})-(\d{2})", src):
            allowed |= {f"{int(d)}.{int(m)}", f"{d}.{m}", f"{int(d)}.{m}", f"{d}.{int(m)}"}
        stray = [n for n in _numbers(o["details"]) if n not in allowed]
        checks.append({"name": "המספרים תואמים לכלים", "ok": not stray,
                       "note": ("לא נמצאו בכלים: " + ", ".join(stray[:4])) if stray else ""})
    if o["train"] in ("A", "B"):
        fc = _call(trace, "fouling_forecast", train=o["train"])
        cleaning = fc.get("status") == "cleaning"
        checks.append({"name": "אין התנגשות עם ניקוי", "ok": not cleaning,
                       "note": "הקו בניקוי עכשיו" if cleaning else ""})
    checks.append({"name": "ה-AI לא מושבת", "ok": not guard.killed(), "note": ""})
    proposer = o.get("proposed_by")
    checks.append({"name": "הפרדת תפקידים", "ok": bool(proposer),
                   "note": (f"הציע: {proposer}. המאשר חייב להיות מהנדס אחר, וזה נאכף בקוד בזמן האישור" if proposer
                            else "לא נרשם מי הציע, ולכן אי אפשר לאכוף שמאשר אחר יחליט")})
    passed = sum(1 for c in checks if c["ok"])
    rv = {"passed": passed, "total": len(checks), "checks": checks, "by": "wo_critic",
          "sim_time": sim_time, "verdict": "ok" if passed == len(checks) else "attention"}
    workorders.set_review(order_id, rv)
    _event("wo_critic", f"בדיקה של הזמנה #{order_id}: {passed}/{len(checks)} בדיקות תקינות",
           "; ".join(c["name"] + (f" ({c['note']})" if c["note"] and not c["ok"] else "") for c in checks if not c["ok"])
           or "כל הבדיקות עברו. ההזמנה מוכנה להחלטת מהנדס.", sim=sim_time, trace=_steps(trace), order_id=order_id,
           status="done" if rv["verdict"] == "ok" else "attention")
    return rv


# ---------------------------------------------------------------- scheduler hook
TICK_HOOKS: list = []  # callables(clock: datetime), run after every simulated hour


def _escalations(sim: str) -> None:
    """The approved automation for the waiting step: requests that wait too long are escalated (automations.tick)."""
    from . import approvals, automations, governance

    q = approvals.queue()
    for esc in automations.tick(sim, q["pending"], automations.wait_pilot_active(q["pending"] + q["history"])):
        governance.audit("approval_escalated", {"item": esc["item"], "waiting_since": esc["since"], "sim_time": sim},
                         None, "automation:escalation", 0)
        _event("escalation", f"הסלמה: {esc['title']}",
               f"מחכה להחלטה יותר מ-{automations.ESCALATE_AFTER_H} שעות. הבקשה סומנה ועלתה לממונה", sim=sim, item=esc["item"])


def on_tick(clock: datetime) -> None:
    """Called by the dashboard ticker after every simulated hour. Never raises."""
    if os.environ.get("PLANT_AGENTS", "1") != "1":
        return
    sim = clock.replace(tzinfo=None).isoformat(timespec="minutes")
    try:
        day = sim[:10]
        if clock.hour == 6 and STATE["last_brief"] != day:
            STATE["last_brief"] = day
            shift_brief(sim)
        if clock.hour % 6 == 0 and STATE["last_draft_check"] != sim and not guard.killed():
            STATE["last_draft_check"] = sim
            draft_orders(sim)
        for o in workorders.list_orders("PENDING"):
            if not o.get("review"):
                review_order(o["id"], sim)
        _escalations(sim)
        for hook in TICK_HOOKS:  # plug-in screens that live on plant time (they register at import)
            hook(clock)
    except Exception as e:  # an agent failure is shown, never stops the plant view
        _event("system", "שגיאת סוכן", f"{type(e).__name__}: {str(e)[:200]}", status="error", sim=sim)


def roster(clock: datetime) -> list[dict]:
    nxt_brief = (clock + timedelta(days=1 if clock.hour >= 6 else 0)).replace(hour=6, minute=0)
    nxt_draft = clock + timedelta(hours=6 - clock.hour % 6)
    out = []
    for a in ROSTER:
        n = {"shift_briefer": nxt_brief, "wo_drafter": nxt_draft}.get(a["id"])
        runs = sum(1 for e in FEED if e["agent"] == a["id"])
        out.append(a | {"next_run": n.strftime("%d.%m %H:%M") if n else "על כל הזמנה חדשה", "runs": runs})
    return out
