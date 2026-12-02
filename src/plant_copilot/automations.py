"""Automations, bottlenecks and the decision center.

The bottleneck detector reads a process map (data/implementation.json: each step's work and wait
minutes and the frictions found in it) and ranks the steps by how much of the cycle they hold. For
the worst step it proposes an automation of the kind that fits its friction. A proposal is only a
request in the approvals center: nothing is switched on without a person approving it.

Every number here comes from the process map or from the live queues. Savings are labelled as an
estimate from the map, never as something measured.
"""

from __future__ import annotations

import json
from datetime import datetime

from . import config

SEVERITY = {"Critical": 1.0, "High": 0.75, "Medium": 0.5, "Low": 0.25}
# what fits each kind of friction, and how far the AI may go (L1 read, L2 recommend, L3 draft, L4 act)
FIX = {
    "WAIT": {"name": "תור אישורים עם התראה והסלמה", "level": "L3 טיוטה",
             "does": "הבקשה נכנסת למרכז האישורים, המאשר מקבל התראה, ואם עברו 4 שעות בלי החלטה היא עולה לממונה",
             "reads": "תור האישורים", "human": "המאשר מחליט. האוטומציה רק מזכירה ומסלימה", "exists": "approvals"},
    "MANUAL": {"name": "קריאה אוטומטית מהמקור ונרמול בקוד", "level": "L1 קריאה בלבד",
               "does": "המערכת קוראת את הנתון מהמקור לקריאה בלבד, מנרמלת ומציגה אותו, בלי ייצוא ידני",
               "reads": "Historian לקריאה בלבד", "human": "אין פעולה במתקן. מהנדס רואה את התוצאה", "exists": "twin"},
    "REWORK": {"name": "חישוב בקוד עם בדיקות", "level": "L1 קריאה בלבד",
               "does": "הנוסחה עוברת מאקסל לקוד שנבדק בבדיקות אוטומטיות, כך שאין טעות העתקה",
               "reads": "נתוני התהליך", "human": "מהנדס בודק את התוצאה בפעם הראשונה", "exists": "ops"},
    "CONTEXT": {"name": "חיפוש במסמכים עם ציטוט עמוד", "level": "L2 המלצה",
                "does": "שאלה בעברית מחזירה תשובה רק מתוך המסמכים, עם מסמך ועמוד",
                "reads": "ספריית המסמכים לפי הרשאה", "human": "המהנדס קורא את המקור לפני שהוא פועל", "exists": "eng"},
}
DIAG_FIX = {"name": "אבחון אוטומטי עם ראיות", "level": "L2 המלצה",
            "does": "בדיקות בקוד מזהות את הגורם הסביר (משאבה, חיישן, טיפול מקדים, ממברנות) ומציגות את הראיה במספרים",
            "reads": "נתוני התהליך ומודל המשאבה", "human": "המהנדס מאשר את האבחנה לפני כל פעולה", "exists": "maint"}
DECISION_FIX = {"name": "הכנת החלטה: אפשרויות, מספרים והמלצה", "level": "L2 המלצה",
                "does": "המערכת מכינה את האפשרויות עם המספרים של כל אחת והמלצה מנומקת. ההחלטה נשארת אצל אדם",
                "reads": "כלי הניתוח והחיזוי", "human": "אדם מחליט, וההחלטה נרשמת ביומן", "exists": "decisions"}


def _process() -> dict:
    return json.loads(config.IMPLEMENTATION_PATH.read_text(encoding="utf-8"))["as_is"]


def bottlenecks() -> dict:
    """Rank the steps of the as-is process by the share of the cycle they hold, worst first."""
    p = _process()
    fr = {f["step"]: f for f in p["frictions"]}
    total = sum(s["exec"] + s.get("wait", 0) for s in p["steps"]) or 1
    rows = []
    for s in p["steps"]:
        t = s["exec"] + s.get("wait", 0)
        f = fr.get(s["n"])
        weight = SEVERITY.get(f["severity"], 0.5) * f["pct"] / 100 if f else 0.0
        waits = s.get("wait", 0) >= 60 and s.get("wait", 0) > 3 * s["exec"]
        if waits or (f and f["type"] == "WAIT"):
            fix = FIX["WAIT"]  # the time is spent waiting for someone, whatever the step is
        elif s.get("decision"):
            fix = DIAG_FIX if s.get("class") == "ai" else DECISION_FIX  # a judgment step gets support, not a robot
        elif f:
            fix = FIX.get(f["type"])
        else:
            fix = None
        rows.append({"n": s["n"], "name": s["name"], "owner": s["owner"], "tool": s["tool"], "exec_min": s["exec"],
                     "wait_min": s.get("wait", 0), "total_min": t, "share_pct": round(100 * t / total, 1),
                     "friction": f, "score": round(t * (1 + weight), 1), "decision": bool(s.get("decision")),
                     "fix": fix, "saving_min": round(t * f["pct"] / 100) if f else (s.get("wait", 0) if waits else 0),
                     "saving_is_cap": not f and waits})
    ranked = sorted(rows, key=lambda r: -r["score"])
    return {"trigger": p["trigger"], "steps": rows, "ranked": ranked, "total_min": total,
            "bottleneck": ranked[0] if ranked else None,
            "note": "זמני העבודה וההמתנה ושיעור הפגיעה לקוחים ממפת התהליך הקיים (הערכה לשלב ההדגמה). "
                    "במתקן אמיתי מודדים אותם בשבועיים הראשונים, וזה מה שהדירוג הזה צריך."}


def measured_queue(items: list[dict]) -> dict:
    """The approvals queue as it is now: how long decided items waited and how old open ones are."""
    def ts(x):
        try:
            return datetime.fromisoformat(x)
        except (TypeError, ValueError):
            return None
    now = datetime.now()
    waits = [(ts(i.get("decided_at")) - ts(i.get("created"))).total_seconds() / 60 for i in items
             if ts(i.get("decided_at")) and ts(i.get("created"))]
    open_age = [(now - ts(i["created"])).total_seconds() / 60 for i in items
                if i.get("status") in ("PENDING", "RETURNED") and ts(i.get("created"))]
    waits = [w for w in waits if w >= 0]
    return {"decided": len(waits), "median_wait_min": round(sorted(waits)[len(waits) // 2], 1) if waits else None,
            "open": len(open_age), "oldest_open_min": round(max(open_age), 1) if open_age else None}


def catalog(roster: list[dict]) -> list[dict]:
    """What already runs by itself in the Hub, its trigger, what it reads and who controls it."""
    out = [{"name": a["name"], "trigger": a["trigger"], "reads": a["does"], "human": a["human"],
            "kind": "סוכן", "runs": a.get("runs", 0), "next": a.get("next_run")} for a in roster]
    out += [
        {"name": "ניתוב בקשות לאישור", "trigger": "כל הצעה של סוכן או אדם", "reads": "הבקשה והראיות",
         "human": "מהנדס שלא הציע מאשר", "kind": "זרימה"},
        {"name": "סינון ניסיונות עקיפה", "trigger": "כל טקסט שחוזר מכלי או ממסמך", "reads": "הטקסט בלבד",
         "human": "כל סימון נרשם ביומן", "kind": "הגנה"},
        {"name": "תקרת עלות יומית", "trigger": "כל קריאה למודל", "reads": "יומן הקריאות",
         "human": "בהגעה לתקרה הסוכנים עוברים לתבנית קבועה", "kind": "הגנה"},
        {"name": "שליחה למערכת האחזקה", "trigger": "אישור של הזמנת עבודה", "reads": "ההזמנה שאושרה",
         "human": "רק אחרי אישור אדם", "kind": "זרימה"},
        {"name": "מזהה צווארי בקבוק", "trigger": "לחיצה על \"הצע אוטומציה\"", "reads": "מפת התהליך ותור האישורים",
         "human": "ההצעה עוברת למרכז האישורים", "kind": "הצעה"},
    ]
    return out


def proposal(step_n: int) -> dict:
    """The approval request for automating one step of the process."""
    b = bottlenecks()
    s = next((x for x in b["steps"] if x["n"] == step_n), None)
    if not s:
        raise KeyError(step_n)
    fx = s["fix"] or DECISION_FIX
    f = s["friction"]
    ev = [f"שלב {s['n']}: {s['name']} · {s['exec_min']} דקות עבודה ו-{s['wait_min']} דקות המתנה, "
          f"{s['share_pct']}% מזמן המחזור",
          (f"חיכוך: {f['desc']} ({f['type']}, {f['severity']}, בערך {f['pct']}% מהמקרים)" if f else "אין חיכוך מתועד בשלב"),
          f"רמת AI מוצעת: {fx['level']}. {fx['human']}",
          (f"חיסכון אפשרי: עד {s['saving_min']} דקות המתנה לאירוע (התקרה, לפי מפת התהליך)" if s.get("saving_is_cap")
           else f"חיסכון משוער: כ-{s['saving_min']} דקות לאירוע (הערכה ממפת התהליך, לא מדידה)")]
    return {"kind": "automation", "title": f"אוטומציה לשלב {s['n']}: {fx['name']}",
            "request": f"{fx['does']}. במקום: {s['name']} ({s['owner']}, {s['tool']}).",
            "evidence": ev, "risk": "נמוך" if fx["level"].startswith(("L1", "L2")) else "בינוני",
            "affected": [s["owner"], fx["reads"]],
            "action": "פיילוט של שבועיים על התהליך הזה, עם מדידה לפני ואחרי. שום דבר לא מופעל לפני אישור",
            "ref": f"auto-step-{s['n']}", "screen": fx["exists"]}


# ---------------------------------------------------------------- after the proposal: pilots that really run
# An approved proposal becomes a pilot. The one for a waiting step ("approvals queue with a reminder and
# escalation") is implemented here and runs on plant time: every request that has waited ESCALATE_AFTER_H
# simulated hours without a decision is escalated. In the demo an escalation is a mark on the request and
# an event in the agents' feed; in an organisation it would be a message to the approver's manager.
ESCALATE_AFTER_H = 4


def _state_path():
    return config.DATA_DIR / "automation_state.json"


def state() -> dict:
    try:
        st = json.loads(_state_path().read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        st = {}
    st.setdefault("watch", {})
    st.setdefault("log", [])
    return st


def _save_state(st: dict) -> None:
    try:
        _state_path().write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def proposals(items: list[dict]) -> dict[int, dict]:
    """The newest automation proposal for each process step, from the approvals center."""
    out: dict[int, dict] = {}
    for it in sorted(items, key=lambda x: x.get("created") or ""):
        ref = it.get("ref") or ""
        if it.get("kind") == "automation" and ref.startswith("auto-step-") and ref.rsplit("-", 1)[1].isdigit():
            out[int(ref.rsplit("-", 1)[1])] = {"item": it["id"], "status": it["status"], "status_he": it.get("status_he"),
                                               "proposed_by": it.get("proposed_by"), "reviewer": it.get("reviewer"),
                                               "decided_at": it.get("decided_at"), "created": it.get("created")}
    return out


def pilots(items: list[dict]) -> list[dict]:
    """Approved proposals: what each one does now, and whether this Hub runs it or only hosts the capability."""
    steps = {x["n"]: x for x in bottlenecks()["steps"]}
    st = state()
    out = []
    for n, p in sorted(proposals(items).items()):
        if p["status"] != "APPROVED" or n not in steps:
            continue
        fx = steps[n]["fix"] or DECISION_FIX
        runs = fx is FIX["WAIT"]
        row = {"step": n, "step_name": steps[n]["name"], "name": fx["name"], "does": fx["does"], "human": fx["human"],
               "level": fx["level"], "screen": fx["exists"], "item": p["item"], "approved_by": p["reviewer"],
               "approved_at": p["decided_at"], "runs": runs}
        if runs:
            row |= {"watching": len(st["watch"]), "escalated_open": sum(1 for w in st["watch"].values() if w.get("escalated")),
                    "escalated_total": len(st["log"]), "after_hours": ESCALATE_AFTER_H, "log": st["log"][-5:][::-1]}
        out.append(row)
    return out


def wait_pilot_active(items: list[dict]) -> bool:
    return any(p["runs"] for p in pilots(items))


def tick(sim_now: str, pending: list[dict], active: bool) -> list[dict]:
    """One simulated hour. Returns the requests escalated in this hour. Does nothing unless the pilot is active."""
    st = state()
    watch = st["watch"]
    open_ids = {it["id"] for it in pending}
    changed = False
    for k in [k for k in watch if k not in open_ids]:  # decided since: no longer waiting
        del watch[k]
        changed = True
    new = []
    if active:
        now = datetime.fromisoformat(sim_now)
        for it in pending:
            w = watch.get(it["id"])
            if w is None:
                watch[it["id"]] = {"since": sim_now, "escalated": None, "title": it.get("title", "")}
                changed = True
            elif not w.get("escalated") and (now - datetime.fromisoformat(w["since"])).total_seconds() >= ESCALATE_AFTER_H * 3600:
                w["escalated"] = sim_now
                rec = {"item": it["id"], "title": it.get("title", ""), "since": w["since"], "at": sim_now}
                st["log"].append(rec)
                st["log"] = st["log"][-50:]
                new.append(rec)
                changed = True
    elif watch:
        watch.clear()
        changed = True
    if changed:
        _save_state(st)
    return new
