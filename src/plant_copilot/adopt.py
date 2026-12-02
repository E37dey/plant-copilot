"""Adoption and measured value. Deterministic code over the records the system already keeps; no model.

Part 1, adoption. Every number is counted from a record this demo system wrote (nothing is copied, nothing is
generated):
  - sign-ins              governance audit log, tool "login"                                          wall time
  - questions             the model-call log (guard.asks): plant-assistant calls only (records with no
                          `agent`), plus "docs_ask" lines of the document assistant in the audit log  wall time
  - proposals, decisions  the audit line every proposing or deciding route writes (it survives a demo
                          reset, which empties the stores), plus store rows that have no such line
                          (matched on person, kind of act and time, so nothing is counted twice)       wall time
  - uploads and actions   other human lines of the audit log ("by" names the person). The demo controls
                          (advance, pause, reset) are the presenter's, not use: listed apart           wall time
  - agent runs            the agents' feed, stamped with the PLANT clock                              plant time
Screen views are not recorded per person, so a viewer's use shows only as sign-ins and questions.

Privacy. With a handful of users there is no anonymity: a pseudonym, or a row that keeps role and department,
names the person. So below engineer the API returns totals, groups of MIN_GROUP people or more, and the
person's own row only (view_for builds that answer as a whitelist). Adoption is measured to plan training.

Part 2, value. A ledger of what the hub claims against what the data can measure:
  - each initiative of the portfolio with the estimate hub.portfolio already computes (reused, not redone);
  - each membrane clean (CIP): the normalised-flow recovery is the chemicals screen's own number
    (chem.cleanings), and the same windows give specific energy and what else moved (temperature, load,
    salinity, turbidity). The energy difference in the 48-hour window is shown next to the clean's chemical cost
    (chem.dosing) and its hours offline, because a clean is done for capacity, not for 48 hours of energy;
  - every approved request: the simulator takes no input from the approvals center (a test checks its imports),
    so there is no effect in the data to measure, and the ledger says so.
Money for a physical effect uses only the official time-of-use tariff (tariff.rate_at, high voltage, energy).
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import threading
from bisect import bisect_right
from datetime import datetime, timedelta
from pathlib import Path

from . import config

ROLE_HE = {"viewer": "צופה", "operator": "מפעיל", "engineer": "מהנדס"}
TYPES = ("sign_in", "question", "proposal", "decision", "upload", "action")
TREND_DAYS = 30
MIN_GROUP = 3  # below engineer, a group is broken out only with at least this many people

# What a feature is, and how it is recognised: an audit tool of a human record, or the `kind` of a store item.
FEATURES = [
    ("assistant", "עוזר המתקן: שאלה", (), ()),
    ("docs", "עוזר מסמכים (RAG)", ("docs_ask", "docs_search", "docs_page", "docs_upload"), ()),
    ("approve", "החלטה במרכז האישורים", (), ()),
    ("comment", "הערה במרכז האישורים", ("approval_comment",), ()),
    ("workorder", "הצעת הזמנת עבודה", (), ("work_order",)),
    ("decisions", "מרכז החלטות: בחירת אפשרות", ("decision_choice",), ()),
    ("dosing", "שינוי מינון", (), ("dosing",)),
    ("setpoint", "שינוי נקודת עבודה", (), ("setpoint",)),
    ("finance", "דוח כספי", ("finance_csv",), ("finance_report",)),
    ("quote", "שרטוט להצעת מחיר", ("engbom_upload", "engbom_upload_refused", "engbom_sample", "engbom_remove",
                                   "engbom_vision_run", "engbom_vision_scan", "engbom_vision_failed", "engbom_vision_refused"),
     ("quote",)),
    ("procurement", "המלצת ספק", (), ("procurement",)),
    ("automation", "הצעת אוטומציה", (), ("automation",)),
    ("pilot", "החלטת פיילוט", (), ("pilot",)),
    ("schedule", "דפוס הפעלה", (), ("schedule",)),
    ("portfolio", "תיק יוזמות: רעיון או שלב", ("submit_idea", "portfolio_stage"), ()),
    ("byod", "הנתונים שלך: העלאה וניתוח", ("byod_upload", "byod_upload_refused", "byod_sample", "byod_analyse", "byod_remove"), ()),
    ("agents", "הפעלת סוכן ידנית", ("agent_run",), ()),
    ("kill", "מתג השבתת AI", ("kill_switch",), ()),
]
FEATURE_HE = {f[0]: f[1] for f in FEATURES}
TOOL_FEATURE = {t: f[0] for f in FEATURES for t in f[2]}
KIND_FEATURE = {k: f[0] for f in FEATURES for k in f[3]}
UPLOAD_TOOLS = {"byod_upload", "engbom_upload", "docs_upload"}
DEMO_TOOLS = {"advance", "pause", "demo_reset"}  # the presenter's controls: not use of the system
# The audit line of every route that files or decides a request: (type, feature). These lines are the record
# of the act that survives a demo reset; a store row is counted only when no such line matches it.
STORE_ACTS = {
    "chem_dosing_proposal": ("proposal", "dosing"), "sites_setpoint_proposal": ("proposal", "setpoint"),
    "finance_report_request": ("proposal", "finance"), "procurement_request": ("proposal", "procurement"),
    "automation_proposal": ("proposal", "automation"), "engbom_quote_request": ("proposal", "quote"),
    "aitools_pilot_decision": ("proposal", "pilot"), "optim_schedule_proposal": ("proposal", "schedule"),
    "propose_work_order": ("proposal", "workorder"),
    "approval_decision": ("decision", "approve"), "decide_work_order": ("decision", "approve"),
}
STORE_TOOLS = set(STORE_ACTS)
MATCH_S = 180  # an audit line and the store row of the same request are written seconds apart


def _ts(s) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(str(s)[:19])
    except ValueError:
        return None


def _l(s) -> str:
    """Keep a left-to-right fragment (a number with its unit) in place inside a Hebrew sentence."""
    return f"⁦{s}⁩"


def _times(n: int) -> str:
    return "פעם אחת" if n == 1 else f"{n} פעמים"


def _day(t) -> str | None:
    """Dates only, wherever a time could be a person's act."""
    if t is None:
        return None
    return (t.isoformat() if isinstance(t, datetime) else str(t))[:10]


def departments() -> dict:
    """Example mapping of the demo users to departments (data/adopt_departments.json)."""
    try:
        d = json.loads((config.ROOT / "data" / "adopt_departments.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"departments": {}, "_note": ""}
    return {"departments": dict(d.get("departments") or {}), "_note": d.get("_note", "")}


# ---------------------------------------------------------------- 1. records -> events
def events_from(audit_recs: list[dict], asks: list[dict], approval_rows: list[dict], wo_rows: list[dict],
                users: list[dict]) -> tuple[list[dict], dict]:
    """One event per recorded act of a person: {ts, user (id), type, feature, src}.

    Returns (events, skipped): what was not counted as a person's act, by reason."""
    by_name = {u["name"]: u["id"] for u in users}
    ids = {u["id"] for u in users}
    ev: list[dict] = []
    skipped = {"software": 0, "demo_controls": 0, "failed_sign_in": 0, "unknown_person": 0, "unreadable": 0,
               "duplicate_request": 0, "same_act_in_store": 0}

    def add(ts, uid, typ, feat, src):
        t = _ts(ts)
        if t is None:
            skipped["unreadable"] += 1
            return None
        if uid is None:
            skipped["unknown_person"] += 1
            return None
        e = {"ts": t, "user": uid, "type": typ, "feature": feat, "src": src}
        ev.append(e)
        return e

    pool: dict = {}  # (type, user) -> times of store-backed acts taken from the audit log, not yet matched
    for r in audit_recs:
        tool, caller, args = r.get("tool"), str(r.get("caller") or ""), r.get("args") or {}
        if tool == "login":
            if not args.get("ok"):
                skipped["failed_sign_in"] += 1
                continue
            u = str(args.get("user") or "")
            add(r.get("ts"), u if u in ids else None, "sign_in", None, "audit")
            continue
        if tool in DEMO_TOOLS:
            skipped["demo_controls"] += 1
            continue
        if tool in STORE_ACTS:
            typ, feat = STORE_ACTS[tool]
            name = args.get("by") if caller == "human" else (
                caller.split(":")[1] if caller.startswith(("dashboard:", "assistant:")) and caller.count(":") >= 2 else None)
            if not name:  # an agent opened it: software
                skipped["software"] += 1
                continue
            if args.get("duplicate"):  # the route found an open request and filed nothing
                skipped["duplicate_request"] += 1
                continue
            e = add(r.get("ts"), by_name.get(name), typ, feat, "audit")
            if e:
                pool.setdefault((typ, e["user"]), []).append(e["ts"])
            continue
        if caller.startswith("rag:"):
            typ = "question" if tool == "docs_ask" else "upload" if tool in UPLOAD_TOOLS else "action"
            add(r.get("ts"), by_name.get(caller[4:]), typ, "docs", "audit")
            continue
        if caller != "human":
            skipped["software"] += 1
            continue
        name = args.get("by") or args.get("who")
        typ = "upload" if tool in UPLOAD_TOOLS else "action"
        add(r.get("ts"), by_name.get(name), typ, TOOL_FEATURE.get(tool, "other:" + str(tool)), "audit")
    for a in asks:
        # Only the plant assistant's own calls. The documents assistant (agent docs_rag) and the drawing reader
        # (engbom_vision) are counted from their audit line; the agents' calls are software.
        if a.get("agent"):
            skipped["software"] += 1
            continue
        add(a.get("ts"), by_name.get(a.get("user")), "question", "assistant", "asks")

    def store(ts, name, typ, feat, src):
        uid, t = by_name.get(name), _ts(ts)
        if uid is not None and t is not None:
            lst = pool.get((typ, uid), [])
            hit = next((x for x in lst if abs((x - t).total_seconds()) <= MATCH_S), None)
            if hit is not None:  # the same act, already counted from its audit line
                lst.remove(hit)
                skipped["same_act_in_store"] += 1
                return
        add(ts, uid, typ, feat, src)

    for row in approval_rows:
        store(row.get("created"), row.get("proposed_by"), "proposal",
              KIND_FEATURE.get(row.get("kind"), "other:" + str(row.get("kind"))), "approvals")
        if row.get("status") in ("APPROVED", "REJECTED", "RETURNED") and row.get("reviewer"):
            store(row.get("decided_at"), row["reviewer"], "decision", "approve", "approvals")
    for o in wo_rows:
        pb = (o.get("proposed_by") or "").strip()
        if pb.startswith("AI לבקשת "):  # the assistant opened it at this person's request
            pb = pb[len("AI לבקשת "):]
        if o.get("source") == "agent" or not pb:
            skipped["software"] += 1
        else:
            store(o.get("created"), pb, "proposal", "workorder", "workorders")
        if o.get("status") in ("APPROVED", "REJECTED", "RETURNED") and o.get("decided_by"):
            store(o.get("decided_at"), o["decided_by"], "decision", "approve", "workorders")
    ev.sort(key=lambda e: e["ts"])
    return ev, skipped


def in_window(t: datetime, now: datetime, days: int) -> bool:
    """[now - days, now]: both ends included. A record stamped after `now` is in no window."""
    return now - timedelta(days=days) <= t <= now


# ---------------------------------------------------------------- 2. events -> adoption
def summarize(events: list[dict], users: list[dict], now: datetime, depts: dict | None = None,
              role: str | None = None) -> dict:
    """The full answer, with names: active users, activity per person, role and department, features, trend.
    Only an engineer receives it as is (see view_for)."""
    depts = depts or {}
    per = {u["id"]: {"id": u["id"], "name": u["name"], "role": u["role"], "role_he": ROLE_HE.get(u["role"], u["role"]),
                     "dept": depts.get(u["id"]), "counts_30": {t: 0 for t in TYPES}, "total_30": 0,
                     "sign_ins_all": 0, "events_all": 0, "first": None, "last": None,
                     "active_7": False, "active_30": False} for u in users}
    feats: dict = {}
    for e in events:
        p = per.get(e["user"])
        if not p:
            continue
        p["events_all"] += 1
        p["sign_ins_all"] += e["type"] == "sign_in"
        p["first"] = p["first"] or e["ts"]
        p["last"] = e["ts"] if (p["last"] is None or e["ts"] > p["last"]) else p["last"]
        if in_window(e["ts"], now, 7):
            p["active_7"] = True
        if in_window(e["ts"], now, 30):
            p["active_30"] = True
            p["counts_30"][e["type"]] += 1
            p["total_30"] += 1
            if e["feature"]:
                f = feats.setdefault(e["feature"], {"count": 0, "users": set(), "q": 0, "q_users": set(), "last": None})
                f["count"] += 1
                f["users"].add(e["user"])
                if e["type"] == "question":
                    f["q"] += 1
                    f["q_users"].add(e["user"])
                f["last"] = max(f["last"], e["ts"]) if f["last"] else e["ts"]
    people = list(per.values())
    never = [p for p in people if p["sign_ins_all"] == 0]

    def group(key) -> list[dict]:
        out: dict = {}
        for p in people:
            k = p[key] or "-"
            g = out.setdefault(k, {"key": k, "users": 0, "active_7": 0, "active_30": 0, "never": 0,
                                   "counts_30": {t: 0 for t in TYPES}})
            g["users"] += 1
            g["active_7"] += p["active_7"]
            g["active_30"] += p["active_30"]
            g["never"] += p["sign_ins_all"] == 0
            for t in TYPES:
                g["counts_30"][t] += p["counts_30"][t]
        return sorted(out.values(), key=lambda g: (-g["users"], g["key"]))

    by_role = [g | {"label": ROLE_HE.get(g["key"], g["key"])} for g in group("role")]
    by_dept = [g | {"label": g["key"]} for g in group("dept")]
    catalogue = [f[0] for f in FEATURES] + sorted(k for k in feats if k not in FEATURE_HE)
    features = []
    for fid in catalogue:
        f = feats.get(fid)
        features.append({"id": fid, "label": FEATURE_HE.get(fid, "פעולה אחרת: " + fid.split(":", 1)[-1]),
                         "count_30": f["count"] if f else 0, "users_30": len(f["users"]) if f else 0,
                         "questions_30": f["q"] if f else 0, "question_users_30": len(f["q_users"]) if f else 0,
                         "last_day": _day(f["last"]) if f else None})
    used = sorted([f for f in features if f["count_30"]], key=lambda f: (-f["count_30"], f["label"]))
    unused = [f for f in features if not f["count_30"]]
    days = [(now - timedelta(days=i)).date() for i in range(TREND_DAYS - 1, -1, -1)]
    tr = {d: {"users": set(), "acts": 0, "sign_ins": 0} for d in days}
    for e in events:
        if e["user"] in per and e["ts"] <= now and e["ts"].date() in tr:
            t = tr[e["ts"].date()]
            t["users"].add(e["user"])
            t["sign_ins" if e["type"] == "sign_in" else "acts"] += 1
    trend = [{"d": d.isoformat(), "active": len(tr[d]["users"]), "actions": tr[d]["acts"], "sign_ins": tr[d]["sign_ins"]}
             for d in days]
    mine = [e["ts"] for e in events if e["user"] in per]
    first, last = (min(mine), max(mine)) if mine else (None, None)
    rows = [p | {"first": p["first"].isoformat(timespec="minutes") if p["first"] else None,
                 "last": p["last"].isoformat(timespec="minutes") if p["last"] else None,
                 "never_signed_in": p["sign_ins_all"] == 0}
            for p in sorted(people, key=lambda p: (-p["total_30"], p["name"]))]
    steps = next_steps(rows)  # always over everybody: a role filter narrows the list, not the advice
    all_rows = rows
    if role:
        rows = [p for p in rows if p["role"] == role]
    n = len(people)
    return {
        "now": now.isoformat(timespec="minutes"), "registered": n,
        "active_7": sum(p["active_7"] for p in people), "active_30": sum(p["active_30"] for p in people),
        "never_count": len(never),
        "never_signed_in": [{"id": p["id"], "name": p["name"], "role": p["role"], "role_he": p["role_he"]} for p in never],
        "people": rows, "all_people": all_rows, "filter_role": role, "by_role": by_role, "by_dept": by_dept,
        "next_steps": steps, "features_used": used, "features_unused": unused, "trend": trend,
        "events": len(mine), "span": {"first": _day(first), "last": _day(last),
                                      "days": (last.date() - first.date()).days + 1 if mine else 0},
    }


def next_steps(people: list[dict]) -> list[dict]:
    """Written rules, in this order, each with the evidence that fired it. Who to train next and on what."""
    out = []
    for p in people:
        if p["never_signed_in"]:
            out.append({"rule": "never", "user": p["id"], "name": p["name"], "role_he": p["role_he"],
                        "why": "אין אף כניסה ביומן",
                        "step": "כניסה ראשונה ליד העמדה: 15 דקות על המסך שהכי קרוב לעבודה שלו"})
    for p in people:
        if p["never_signed_in"]:
            continue
        c = p["counts_30"]
        acted = p["total_30"] - c["sign_in"]
        if p["total_30"] == 0:
            out.append({"rule": "lapsed", "user": p["id"], "name": p["name"], "role_he": p["role_he"],
                        "why": "נכנס בעבר, אבל אין לו אף רשומה ב-30 הימים האחרונים",
                        "step": "לשאול מה עצר אותו, ולעבור איתו על שאלה אחת מהעבודה שלו"})
        elif acted == 0:
            out.append({"rule": "idle", "user": p["id"], "name": p["name"], "role_he": p["role_he"],
                        "why": ("כניסה אחת" if c["sign_in"] == 1 else f"{c['sign_in']} כניסות") + " ב-30 יום, אף שאלה או פעולה",
                        "step": "שאלה אחת לעוזר על משהו מהעבודה שלו, ביחד"})
        elif p["role"] in ("operator", "engineer") and c["proposal"] == 0 and c["decision"] == 0:
            out.append({"rule": "no_flow", "user": p["id"], "name": p["name"], "role_he": p["role_he"],
                        "why": ("פעולה אחת" if acted == 1 else f"{acted} פעולות") + " ב-30 יום, אף הצעה או החלטה במרכז האישורים",
                        "step": "לעבור איתו מקרה אחד מהצעה ועד החלטה במרכז האישורים"})
    return out


def privacy_text(n: int) -> dict:
    return {"purpose": "המדידה היא לתכנון הדרכה, לא להערכת עובדים.",
            "who_sees": "מהנדס רואה שורה לכל אדם, בשמו. מפעיל וצופה רואים סכומים, קבוצות של 3 אנשים ומעלה, "
                        "ואת השורה של עצמם בלבד.",
            "anonymity": f"עם {n} משתמשים אין אנונימיות: לכן מתחת למהנדס מוצגים רק סכומים. "
                         "בארגון מדידת שימוש לפי אדם דורשת מדיניות כתובה והסכמה."}


# Below engineer the answer is built from these keys only, so a field added later does not leak by default.
_AGGREGATE_KEYS = ("registered", "active_7", "active_30", "never_count", "events", "features_used", "features_unused",
                   "trend", "span", "headline", "note", "sources", "skipped", "agent_runs", "dept_note", "privacy",
                   "read_errors")


def view_for(s: dict, me: dict) -> dict:
    """What this person may see. An engineer: everything, with names. Anyone else: totals, groups of MIN_GROUP
    people or more, and his own row and his own next step. A role filter applies to the engineer's list only."""
    if me.get("role") == "engineer":
        out = {k: v for k, v in s.items() if k != "all_people"}
        return out | {"can_see_names": True, "me": me.get("id")}
    uid = me.get("id")
    own = [p for p in s["all_people"] if uid and p["id"] == uid]

    def groups(gs):
        big = [g for g in gs if g["users"] >= MIN_GROUP]
        return big, len(gs) - len(big)

    roles, roles_hidden = groups(s["by_role"])
    depts, depts_hidden = groups(s["by_dept"])
    return {k: s[k] for k in _AGGREGATE_KEYS if k in s} | {
        "now": _day(s["now"]), "people": [p | {"me": True} for p in own], "never_signed_in": [],
        "next_steps": [x | {"me": True} for x in s["next_steps"] if uid and x["user"] == uid],
        "by_role": roles, "by_role_hidden": roles_hidden, "by_dept": depts, "by_dept_hidden": depts_hidden,
        "filter_role": None, "can_see_names": False, "me": uid}


# ---------------------------------------------------------------- 3. reading the real records
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()


def _cached(path: Path, loader):
    """A parsed log, reused until the file's size or modification time changes."""
    try:
        st = Path(path).stat()
        stamp = (st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = None
    key = str(path)
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] == stamp:
            return hit[1]
    val = loader()
    with _CACHE_LOCK:
        _CACHE[key] = (stamp, val)
    return val


def _store_rows(path: Path, sql: str) -> tuple[list[dict], str | None]:
    """(rows, error). A store that does not exist yet has no rows; one that cannot be read says so."""
    if not path.exists():
        return [], None
    try:
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as e:
        return [], f"{type(e).__name__}: {e}"[:160]
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql)], None
    except sqlite3.Error as e:
        return [], f"{type(e).__name__}: {e}"[:160]
    finally:
        con.close()


def read_records() -> dict:
    """The live records, each through the module that owns it (the two stores read-only, never created)."""
    from . import auth, governance, guard

    audit = _cached(config.AUDIT_PATH, lambda: governance.tail(10 ** 7))  # the whole log; tail() tolerates a torn line
    asks = _cached(guard.ASK_LOG(), guard.asks)
    ap, ap_err = _store_rows(config.DATA_DIR / "approvals.db",
                             "SELECT id, kind, proposed_by, created, status, reviewer, decided_at, title, ref FROM approvals")
    wo, wo_err = _store_rows(config.DATA_DIR / "workorders.db",
                             "SELECT id, source, kind, proposed_by, created, status, decided_by, decided_at, title FROM work_orders")
    return {"audit": audit, "asks": asks, "approvals": ap, "workorders": wo, "users": auth.list_users(),
            "errors": {"approvals": ap_err, "workorders": wo_err}}


def agent_runs() -> dict:
    """Runs of the agents from their feed, on the PLANT clock. The feed keeps its last 60 events."""
    from . import agents

    feed = [e for e in agents.feed(60) if e.get("status") != "running"]
    by: dict = {}
    for e in feed:
        a = by.setdefault(e.get("agent"), {"agent": e.get("agent"), "runs": 0, "last_sim": None})
        a["runs"] += 1
        if e.get("sim_time") and (a["last_sim"] is None or e["sim_time"] > a["last_sim"]):
            a["last_sim"] = e["sim_time"]
    names = {a["id"]: a["name"] for a in agents.ROSTER}
    out = [v | {"name": names.get(v["agent"], v["agent"])} for v in by.values()]
    sims = sorted(e["sim_time"] for e in feed if e.get("sim_time"))
    return {"agents": sorted(out, key=lambda x: -x["runs"]), "events": len(feed),
            "first_sim": sims[0] if sims else None, "last_sim": sims[-1] if sims else None}


def adoption(now: datetime | None = None, role: str | None = None, rec: dict | None = None) -> dict:
    """The full answer (with names). The API passes it through view_for before anyone sees it."""
    rec = rec or read_records()
    now = now or datetime.now()
    dp = departments()
    ev, skipped = events_from(rec["audit"], rec["asks"], rec["approvals"], rec["workorders"], rec["users"])
    s = summarize(ev, rec["users"], now, dp["departments"], role)
    s["skipped"] = skipped
    s["dept_note"] = dp["_note"]
    s["privacy"] = privacy_text(s["registered"])

    def span(xs, k):
        ts = [x for x in (_ts(r.get(k)) for r in xs) if x]
        return (_day(min(ts)), _day(max(ts))) if ts else (None, None)

    runs = agent_runs()
    errs = rec.get("errors") or {}
    he = {"approvals": "מרכז האישורים", "workorders": "הזמנות העבודה"}
    s["read_errors"] = [f"{he[k]} לא נקרא ({v}). הספירה שלו חסרה, היא לא אפס." for k, v in errs.items() if v]
    src = [("audit", "יומן הביקורת החתום", rec["audit"], "ts", "wall", "כניסות, הצעות והחלטות, שאלות למסמכים, העלאות ופעולות"),
           ("asks", "יומן הקריאות למודל", rec["asks"], "ts", "wall", "שאלות לעוזר המתקן"),
           ("approvals", "מרכז האישורים", rec["approvals"], "created", "wall", "הצעות והחלטות שאין להן שורה ביומן"),
           ("workorders", "הזמנות עבודה", rec["workorders"], "created", "wall", "הצעות והחלטות שאין להן שורה ביומן")]
    s["sources"] = [{"id": i, "name": nm, "records": len(xs), "axis": ax, "used_for": uf, "error": errs.get(i),
                     "first": span(xs, k)[0], "last": span(xs, k)[1]} for i, nm, xs, k, ax, uf in src] + [
        {"id": "agents", "name": "פיד הסוכנים", "records": runs["events"], "axis": "plant", "error": None,
         "used_for": "ריצות הסוכנים, לפי שעון המתקן", "first": _day(runs["first_sim"]), "last": _day(runs["last_sim"])}]
    s["agent_runs"] = runs
    s["headline"] = (f"{s['active_7']} מתוך {s['registered']} המשתמשים הרשומים פעלו ב-7 הימים האחרונים, "
                     f"{s['active_30']} ב-30 הימים. "
                     + (f"{s['never_count']} לא נכנסו אף פעם." if s["never_count"] else "כולם נכנסו לפחות פעם אחת."))
    s["note"] = (f"אלה הרשומות האמיתיות של מערכת ההדגמה: {s['registered']} משתמשי הדגמה והיסטוריה קצרה. "
                 "את הפעילות יצר מי שבנה את ההדגמה, בבדיקות ובצילומי המסך שלו, תחת משתמשי ההדגמה: המסך מראה איך מודדים אימוץ, "
                 "לא אימוץ של ארגון. "
                 "שום שימוש לא הושלם בנתונים מדומים. צפייה במסכים לא נרשמת לפי אדם, ולכן צופה נראה כאן רק דרך כניסות ושאלות. "
                 "לחיצות על פקדי ההדגמה (קידום שעון, עצירה, איפוס) לא נספרות כשימוש.")
    return s


# ---------------------------------------------------------------- 4. before / after
BEFORE_H, AFTER_H, MIN_BEFORE = 24, 48, 12


def windows(points: list[tuple[str, dict]], t_change: str, before_n: int = BEFORE_H,
            after_n: int = AFTER_H) -> tuple[list, list]:
    """The chemicals screen's windows (chem.cleanings, which does not return them, so they are mirrored here):
    i = bisect_right over the running hours, before = the `before_n` hours up to and including the change's own
    hour when it is still running, after = the next `after_n` running hours."""
    i = bisect_right([p[0] for p in points], t_change)
    return points[max(0, i - before_n): i], points[i: i + after_n]


def before_after(before: list[float], after: list[float], need_after: int = AFTER_H, min_before: int = MIN_BEFORE) -> dict:
    """Mean of the before window against the median of the after window (the chemicals screen's statistic).
    'too_soon' until the after window is complete; never a number from half a window."""
    nb, na = len(before), len(after)
    if nb < min_before:
        return {"status": "no_before", "n_before": nb, "n_after": na}
    if na < need_after:
        return {"status": "too_soon", "n_before": nb, "n_after": na, "hours_left": need_after - na}
    b, a = statistics.mean(before), statistics.median(after)
    return {"status": "measured", "n_before": nb, "n_after": na, "before": b, "after": a, "diff": a - b,
            "pct": round(100 * (a / b - 1), 1) if b else None,
            "sd_before": statistics.pstdev(before), "sd_after": statistics.pstdev(after)}


def _sec(r: dict) -> float | None:
    return r["power_kw"] / r["perm_flow"] if r.get("perm_flow") else None


CIP_WHY = "הניקוי לא מצדיק את עצמו באנרגיה של 48 שעות. הסיבה לנקות היא להחזיר כושר ייצור, וזה נמדד בספיקה המתוקנת."


def cip_effects(con) -> dict:
    """Every clean of the simulated history. The flow recovery is chem.cleanings' own number; the same windows
    give specific energy, what else moved, and the energy difference in the 48-hour window at the official tariff,
    shown beside the clean's chemical cost (chem.dosing, example prices) and its hours offline."""
    from . import analytics as an
    from . import chem, tariff
    from .historian import latest_ts, rows

    sched = tariff.schedule("hv")
    chem_cost = chem.dosing(con)["cip"]["per_clean_ils"]
    out = []
    for train in ("A", "B"):
        rs = an._running(con, train)
        pts = [(r["ts"], r) for r in rs]
        theirs = {c["ts"]: c for c in chem.cleanings(con, train)}
        for e in rows(con, "SELECT ts FROM events WHERE train=? AND type='CIP' ORDER BY ts", (train,)):
            ts = e["ts"]
            b, a = windows(pts, ts)
            br, ar = [p[1] for p in b], [p[1] for p in a]
            npf = before_after([an._npf(r) for r in br], [an._npf(r) for r in ar])
            c = theirs.get(ts) or {}
            item = {"train": train, "ts": ts, "status": npf["status"], "n_before": npf["n_before"], "n_after": npf["n_after"],
                    "resumed": ar[0]["ts"] if ar else None,
                    "hours_offline": round((datetime.fromisoformat(ar[0]["ts"]) - datetime.fromisoformat(ts)).total_seconds() / 3600)
                    if ar else None,
                    "chem_ils": chem_cost, "chem_screen_pct": c.get("npf_recovered_pct"),
                    "window_before": [br[0]["ts"], br[-1]["ts"]] if br else None,
                    "window_after": [ar[0]["ts"], ar[-1]["ts"]] if ar else None}
            if npf["status"] == "too_soon":
                item["hours_left"] = npf["hours_left"]
            if npf["status"] == "measured":
                sec = before_after([_sec(r) for r in br], [_sec(r) for r in ar])
                m3 = sum(r["perm_flow"] for r in ar)
                dsec = sec["before"] - sec["after"]
                ils, rate_n = 0.0, 0
                if sched:
                    for r in ar:
                        rt = tariff.rate_at(datetime.fromisoformat(r["ts"]), sched=sched)
                        if rt:
                            ils += dsec * r["perm_flow"] * rt["ils_kwh"]
                            rate_n += 1
                mean = statistics.mean
                t_b, t_a = mean([r["feed_temp"] for r in br]), mean([r["feed_temp"] for r in ar])
                q_b, q_a = mean([r["perm_flow"] for r in br]), mean([r["perm_flow"] for r in ar])
                c_b, c_a = mean([r["feed_cond"] for r in br]), mean([r["feed_cond"] for r in ar])
                tu_b, tu_a = mean([r["turbidity"] for r in br]), mean([r["turbidity"] for r in ar])
                flags = []
                if abs(t_a - t_b) >= 0.5:
                    flags.append(f"הטמפרטורה זזה ב-{_l(f'{t_a - t_b:+.1f}°C')}: חלק מהשינוי באנרגיה הוא טמפרטורה, לא ניקוי")
                if abs(q_a / q_b - 1) >= 0.02:
                    flags.append(f"העומס זז ב-{_l(f'{100 * (q_a / q_b - 1):+.1f}%')}")
                if abs(c_a / c_b - 1) >= 0.01:
                    flags.append(f"מליחות ההזנה זזה ב-{_l(f'{100 * (c_a / c_b - 1):+.1f}%')}")
                if tu_b and abs(tu_a / tu_b - 1) >= 0.5:
                    flags.append(f"העכירות ביניקה זזה ב-{_l(f'{100 * (tu_a / tu_b - 1):+.0f}%')}")
                t0 = datetime.fromisoformat(ts)
                rel = lambda s: round((datetime.fromisoformat(s) - t0).total_seconds() / 3600, 2)  # noqa: E731
                item.update(
                    # the chemicals screen's own figure: one number for one clean across the hub
                    npf_pct=c.get("npf_recovered_pct", npf["pct"]),
                    npf_before=round(npf["before"], 3), npf_after=round(npf["after"], 3),
                    npf_sd_before_pct=round(100 * npf["sd_before"] / npf["before"], 1),
                    sec_before=round(sec["before"], 3), sec_after=round(sec["after"], 3), sec_pct=sec["pct"],
                    m3_window=round(m3), kwh_window=round(dsec * m3),
                    ils_window=round(ils) if sched and rate_n == len(ar) else None,
                    temp_before=round(t_b, 2), temp_after=round(t_a, 2), load_pct=round(100 * (q_a / q_b - 1), 1),
                    salinity_pct=round(100 * (c_a / c_b - 1), 1), turb_before=round(tu_b, 2), turb_after=round(tu_a, 2),
                    flags=flags,
                    series=[{"h": rel(p[0]), "v": round(100 * an._npf(p[1]) / npf["before"], 2), "w": "before"} for p in b]
                    + [{"h": rel(p[0]), "v": round(100 * an._npf(p[1]) / npf["before"], 2), "w": "after"} for p in a])
            out.append(item)
    out.sort(key=lambda x: x["ts"])
    done = [c for c in out if c["status"] == "measured"]
    return {
        "as_of": latest_ts(con), "cleans": out, "measured": len(done),
        "too_soon": sum(c["status"] == "too_soon" for c in out), "no_before": sum(c["status"] == "no_before" for c in out),
        "avg_npf_pct": round(statistics.mean(c["npf_pct"] for c in done), 1) if done else None,
        "avg_sec_pct": round(statistics.mean(c["sec_pct"] for c in done), 1) if done else None,
        "avg_ils_window": round(statistics.mean(c["ils_window"] for c in done))
        if done and all(c["ils_window"] is not None for c in done) else None,
        "avg_hours_offline": round(statistics.mean(c["hours_offline"] for c in done)) if done else None,
        "chem_ils_per_clean": chem_cost, "why": CIP_WHY,
        "tariff": "תעו\"ז רשמי, מתח גבוה, רכיב אנרגיה בלבד, לפי השעה (בלי רכיב קיבולת ובלי מע\"מ)" if sched else None,
        "method": (f"אותו חלון ואותו חישוב כמו מסך הכימיקלים: ממוצע {BEFORE_H} שעות הפעולה עד תחילת הניקוי מול חציון "
                   f"{AFTER_H} שעות הפעולה שאחרי החזרה לשירות, באותו קו. ספיקה מתוקנת (NPF) מנורמלת לטמפרטורה ולמליחות; "
                   "אנרגיה סגולית לא, ולכן הטמפרטורה מוצגת לידה. מסך הכימיקלים מציג מספר כבר אחרי 12 שעות; "
                   f"כאן ניקוי נחשב נמדד רק עם {AFTER_H} שעות מלאות. עלות הכימיקלים לניקוי היא של מסך הכימיקלים, במחירים לדוגמה."),
    }


# ---------------------------------------------------------------- 5. the value ledger
NEEDED = {
    "hours": "מדידת זמן למשימה לפני ואחרי (דגימה של שבועיים לפחות), ושיעור האימוץ בפועל של האנשים בהנחה",
    "energy_measured": "תאריך התיקון של המשאבה, ואנרגיה סגולית של אותו קו לפני ואחרי. בסימולציה שום דבר לא מתקן את המשאבה",
    "avoided_outage": "היסטוריית השבתות מלפני ההטמעה, ורישום של כל אירוע שנתפס מוקדם ומה נעשה בעקבותיו",
}
# An approved request: why it has no effect in this data, and what would measure it, by kind.
APPROVED_NEEDED = {
    "dosing": "תאריך השינוי בפועל בחדר הבקרה, וצריכת הכימיקל ואיכות התוצר לפני ואחריו",
    "setpoint": "תאריך השינוי בפועל בבקר, ונתוני הקו לפני ואחריו באותם חלונות",
    "schedule": "הימים שבהם התוכנית הופעלה בפועל, ועלות החשמל שלהם מול ימים דומים בלעדיה",
    "work_order": "תאריך ביצוע העבודה במערכת האחזקה, ונתוני הציוד לפני ואחריה",
    "quote": "מה קרה להצעה: נשלחה, זכתה או לא, וכמה זמן הכנה נחסך",
    "finance_report": "זמן הכנת הדוח לפני ואחרי, ומי השתמש בו",
    "pilot": "מדד ההצלחה של הפיילוט, נמדד לפני ובמהלך הפיילוט",
    "procurement": "המחיר שנסגר מול ההצעה שהומלצה",
    "automation": "זמן התהליך לפני ואחרי ההפעלה",
}
PLANT_KINDS = {"dosing", "setpoint", "schedule", "work_order"}
# Where the use of an initiative shows in the records.
USE_OF = {"ops-cip": ("feature", "decisions"), "eng-rag": ("questions", "docs"), "proc-quotes": ("feature", "procurement"),
          "ops-brief": ("agent", "shift_briefer")}


def ledger(con, adopt: dict, cip: dict, approved: list[dict]) -> dict:
    from . import hub

    pf = hub.portfolio(con)
    feats = {f["id"]: f for f in adopt["features_used"] + adopt["features_unused"]}
    runs = {a["agent"]: a for a in adopt["agent_runs"]["agents"]}
    rows_ = []
    for x in pf["items"]:
        if not x["value_ils"]:
            continue
        use = USE_OF.get(x["id"])
        f = feats.get(use[1]) if use else None
        f = f or {"users_30": 0, "count_30": 0, "questions_30": 0, "question_users_30": 0,
                  "label": FEATURE_HE.get(use[1], use[1]) if use else ""}
        if use and use[0] == "questions":
            used = (f"שאלות לעוזר המסמכים בהדגמה: {f['questions_30']}, מ-{f['question_users_30']} מתוך {adopt['registered']} "
                    "המשתמשים ב-30 יום. חיפושים ופתיחת עמודים לא נספרים כאן")
        elif use and use[0] == "feature":
            used = f"בשימוש בהדגמה: {f['users_30']} מתוך {adopt['registered']} המשתמשים, {_times(f['count_30'])} ב-30 יום. נספר לפי: {f['label']}"
        elif use:
            r = runs.get(use[1])
            used = f"הסוכן רץ {_times(r['runs'] if r else 0)} בפיד (שעון המתקן). קריאת התדריך עצמה לא נרשמת"
        else:
            used = "השימוש בה לא נרשם ביומן לפי אדם"
        measured = ("העודף נמדד על המתקן המדומה, אבל זה מחיר התקלה, לא חיסכון: חיסכון נמדד רק אחרי תיקון"
                    if x["basis_type"] == "energy_measured" else "אין מדידה של התוצאה")
        rows_.append({"kind": "initiative", "id": x["id"], "name": x["name"], "stage_he": x["stage_he"],
                      "estimate_ils_year": x["value_ils"], "estimate_basis": x["value_basis"], "measured": measured,
                      "use": used, "status": "estimate", "needed": NEEDED.get(x["basis_type"], "הגדרת מדד תוצאה ונתוני בסיס")})
    if cip["cleans"]:
        m = cip["measured"]
        money = (f" הפרש אנרגיה בחלון המדידה (48 שעות): {_l(f'₪{cip['avg_ils_window']:,}')} לניקוי בממוצע, בתעריף הרשמי, "
                 f"מול {_l(f'₪{cip['chem_ils_per_clean']:,}')} כימיקלים לניקוי (מחירים לדוגמה) וכ-{cip['avg_hours_offline']} שעות בלי ייצור. "
                 + CIP_WHY) if m and cip["avg_ils_window"] is not None else ""
        rows_.append({
            "kind": "change", "id": "cip", "name": f"ניקויי ממברנות (CIP), {len(cip['cleans'])} בהיסטוריה המדומה",
            "estimate_ils_year": None, "estimate_basis": "אין טענה בתיק: זה שינוי בתפעול, לא יוזמת AI",
            "measured": (f"{m} ניקויים נמדדו: ספיקה מתוקנת {_l(f'{cip['avg_npf_pct']:+.1f}%')} בממוצע, כמו במסך הכימיקלים." + money
                         if m else "עוד אין ניקוי עם שני חלונות מלאים"),
            "use": "השפעת הניקוי עצמו, לא של החיזוי שהמליץ עליו: בסימולציה הניקוי מתחיל לפי כלל המתקן",
            "status": "measured" if m else "too_soon",
            "needed": "" if m else f"{AFTER_H} שעות פעולה אחרי הניקוי"})
    for a in approved:
        plant = a["kind"] in PLANT_KINDS
        rows_.append({"kind": "approved", "id": a["id"], "name": a["title"], "kind_he": a["kind_he"],
                      "decided_day": _day(_ts(a["decided_at"])),
                      "estimate_ils_year": None, "estimate_basis": "ההערכה, אם יש, כתובה בבקשה עצמה במרכז האישורים",
                      "measured": ("אין מה למדוד בנתונים: הסימולציה לא מיישמת שינוי שאושר" if plant
                                   else "אין לזה ביטוי בנתוני המתקן המדומה"),
                      "use": "אושר במרכז האישורים", "status": "not_measurable",
                      "needed": APPROVED_NEEDED.get(a["kind"], "מדד תוצאה ונתוני בסיס")})
    claimed = sum(r["estimate_ils_year"] or 0 for r in rows_)
    measured_ils = sum(r["estimate_ils_year"] or 0 for r in rows_ if r["status"] == "measured")
    counts = {s: sum(r["status"] == s for r in rows_) for s in ("measured", "too_soon", "estimate", "not_measurable")}
    pct = round(100 * measured_ils / claimed) if claimed else None
    return {
        "rows": rows_, "claimed_ils_year": claimed, "measured_ils_year": measured_ils, "measured_pct": pct,
        "estimate_ils_year": claimed - measured_ils, "counts": counts,
        "not_estimated": [x["name"] for x in pf["items"] if not x["value_ils"]],
    }


def approved_items() -> tuple[list[dict], list[str]]:
    """Approved requests of both stores, and a note for each store that could not be read."""
    from . import approvals

    out, errs = [], []
    ap, e1 = _store_rows(config.DATA_DIR / "approvals.db",
                         "SELECT id, kind, title, decided_at FROM approvals WHERE status='APPROVED' ORDER BY decided_at DESC")
    for r in ap:
        out.append({"id": f"ap-{r['id']}", "kind": r["kind"], "kind_he": approvals.KIND_HE.get(r["kind"], r["kind"]),
                    "title": r["title"], "decided_at": r["decided_at"]})
    wo, e2 = _store_rows(config.DATA_DIR / "workorders.db",
                         "SELECT id, title, decided_at FROM work_orders WHERE status='APPROVED' ORDER BY decided_at DESC")
    for r in wo:
        out.append({"id": f"wo-{r['id']}", "kind": "work_order", "kind_he": approvals.KIND_HE["work_order"],
                    "title": r["title"], "decided_at": r["decided_at"]})
    errs += [f"מרכז האישורים לא נקרא ({e1})"] if e1 else []
    errs += [f"הזמנות העבודה לא נקראו ({e2})"] if e2 else []
    return out, errs


def value(con, adopt: dict) -> dict:
    cip = cip_effects(con)
    appr, errs = approved_items()
    return {"cip": cip, "ledger": ledger(con, adopt, cip, appr), "read_errors": errs,
            "simulator_note": ("הסימולטור לא מקבל קלט ממרכז האישורים: מינון, נקודת עבודה או הזמנת עבודה שאושרו לא משנים "
                               "את הנתונים, וניקוי מתחיל לפי כלל המתקן (OM-3.1). לכן לשינוי שאושר אין כאן השפעה למדוד."),
            "limits": ("השוואה של לפני ואחרי על קו אחד היא לא ניסוי מבוקר: אין קבוצת ביקורת, והקו מתלכלך מחדש מיד אחרי הניקוי. "
                       "מה שזז באותם חלונות (טמפרטורה, עומס, מליחות, עכירות) מוצג ליד כל ניקוי."),
            "tariff_note": cip["tariff"]}
