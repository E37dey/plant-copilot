"""Human approval center: one queue for everything an agent or a person proposes.

Work orders keep their own table (workorders.py); this module stores the other kinds
(a supplier recommendation, a proposed document update) and the comments on any item,
and builds the single list the approval screen shows. Approving changes demo records
only: nothing is ordered, sent or switched on.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

from . import config, workorders

_lock = threading.Lock()
SCHEMA = """
CREATE TABLE IF NOT EXISTS approvals (
  id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, origin TEXT, proposed_by TEXT, title TEXT, request TEXT,
  evidence TEXT, risk TEXT, affected TEXT, action TEXT, created TEXT, status TEXT,
  reviewer TEXT, decided_at TEXT, ref TEXT);
CREATE TABLE IF NOT EXISTS comments (item TEXT, who TEXT, text TEXT, at TEXT);
"""
KIND_HE = {"work_order": "הזמנת עבודה", "procurement": "המלצת ספק", "doc_update": "עדכון מסמך", "automation": "הצעת אוטומציה",
           "finance_report": "דוח כספי", "quote": "הצעת מחיר", "dosing": "שינוי מינון", "setpoint": "שינוי נקודת עבודה",
           "pilot": "החלטת פיילוט", "schedule": "דפוס הפעלה"}
STATUS_HE = {"PENDING": "ממתינה", "APPROVED": "אושרה", "REJECTED": "נדחתה", "RETURNED": "הוחזרה לבדיקה"}


def _db(path: Path | None = None) -> sqlite3.Connection:
    p = Path(path or (config.DATA_DIR / "approvals.db"))
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def create(kind: str, origin: str, proposed_by: str, title: str, request: str, evidence: list[str],
           risk: str, affected: list[str], action: str, ref: str = "", path: Path | None = None) -> dict:
    with _lock:
        con = _db(path)
        dup = con.execute("SELECT id FROM approvals WHERE kind=? AND ref=? AND status IN ('PENDING','RETURNED')",
                          (kind, ref)).fetchone() if ref else None
        if dup:
            return {"id": f"ap-{dup['id']}", "duplicate": True, "note": "כבר יש בקשה פתוחה לאותו נושא"}
        cur = con.execute(
            "INSERT INTO approvals (kind, origin, proposed_by, title, request, evidence, risk, affected, action, created, status, ref) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,'PENDING',?)",
            (kind, origin, proposed_by, title[:200], request[:2000], json.dumps(evidence, ensure_ascii=False), risk,
             json.dumps(affected, ensure_ascii=False), action[:300], time.strftime("%Y-%m-%dT%H:%M"), ref))
        con.commit()
        return {"id": f"ap-{cur.lastrowid}", "status": "PENDING", "note": "הבקשה נשלחה למרכז האישורים. שום דבר לא בוצע."}


def comments(item: str, path: Path | None = None) -> list[dict]:
    return [dict(r) for r in _db(path).execute("SELECT who, text, at FROM comments WHERE item=? ORDER BY at", (item,))]


def add_comment(item: str, who: str, text: str, path: Path | None = None) -> dict:
    with _lock:
        con = _db(path)
        con.execute("INSERT INTO comments VALUES (?,?,?,?)", (item, who[:80], text[:1000], time.strftime("%Y-%m-%dT%H:%M")))
        con.commit()
    return {"ok": True}


def _from_wo(o: dict) -> dict:
    rv = o.get("review") or {}
    return {
        "id": f"wo-{o['id']}", "kind": "work_order", "kind_he": KIND_HE["work_order"],
        "origin": {"agent": "סוכן הזמנות", "human": "מפעיל", "ai": "העוזר"}.get(o["source"], o["source"]),
        "proposed_by": o.get("proposed_by") or o["source"], "title": o["title"], "request": o["details"],
        "evidence": [o["details"]] + ([f"סוכן מבקר: {rv['passed']}/{rv['total']} בדיקות"] if rv else []),
        "checks": rv.get("checks", []), "risk": {"high": "גבוה", "medium": "בינוני", "low": "נמוך"}.get(o["priority"], o["priority"]),
        "affected": [f"קו {o['train']}", o["kind"]], "action": "שליחה למערכת האחזקה (במצב הדגמה: לקובץ מקומי)",
        "created": o["created"], "status": o["status"], "status_he": STATUS_HE.get(o["status"], o["status"]),
        "reviewer": o.get("decided_by"), "decided_at": o.get("decided_at"), "ref": o.get("airtable_id") or "",
    }


def _from_row(r: sqlite3.Row) -> dict:
    d = dict(r)
    return {**d, "id": f"ap-{d['id']}", "kind_he": KIND_HE.get(d["kind"], d["kind"]), "evidence": json.loads(d["evidence"] or "[]"),
            "affected": json.loads(d["affected"] or "[]"), "checks": [], "status_he": STATUS_HE.get(d["status"], d["status"])}


def queue(path: Path | None = None) -> dict:
    items = [_from_wo(o) for o in workorders.list_orders()] + [_from_row(r) for r in
                                                               _db(path).execute("SELECT * FROM approvals ORDER BY id DESC LIMIT 100")]
    for it in items:
        it["comments"] = comments(it["id"], path)
    items.sort(key=lambda x: (x["status"] not in ("PENDING", "RETURNED"), x["created"] or ""), reverse=False)
    pend = [x for x in items if x["status"] in ("PENDING", "RETURNED")]
    done = sorted([x for x in items if x not in pend], key=lambda x: x.get("decided_at") or "", reverse=True)
    return {"pending": sorted(pend, key=lambda x: x["created"] or "", reverse=True), "history": done[:30],
            "counts": {"pending": len(pend), "approved": sum(x["status"] == "APPROVED" for x in items),
                       "rejected": sum(x["status"] == "REJECTED" for x in items)}}


def same_person(proposed_by: str | None, who: str | None) -> bool:
    """Separation of duties. An order the assistant opened at a person's request is recorded as
    "AI לבקשת <name>": that person asked for it, so that person may not decide it either."""
    p, w = (proposed_by or "").strip(), (who or "").strip()
    return bool(p and w and (p == w or w in p))


def decide(item: str, verdict: str, who: str, note: str = "", path: Path | None = None) -> dict:
    """verdict: approve | reject | return. Whoever proposed an item cannot decide it."""
    if verdict not in ("approve", "reject", "return"):
        raise ValueError("verdict must be approve, reject or return")
    # The note is stored only after the decision went through: a refused decision (separation of duties,
    # unknown item) must not leave the refused person's comment on the request.
    if item.startswith("wo-"):
        if not item[3:].isdigit():
            raise KeyError(item)
        oid = int(item[3:])
        out = workorders.return_for_review(oid, who) if verdict == "return" else workorders.decide(oid, verdict == "approve", who)
        if note:
            add_comment(item, who, note, path)
        return out
    if not item.startswith("ap-") or not item[3:].isdigit():
        raise KeyError(item)
    out = _decide_request(item, verdict, who, path)
    if note and out.pop("_decided", False):
        add_comment(item, who, note, path)
    out.pop("_decided", None)
    return out


def _decide_request(item: str, verdict: str, who: str, path: Path | None) -> dict:
    with _lock:
        con = _db(path)
        r = con.execute("SELECT * FROM approvals WHERE id=?", (int(item[3:]),)).fetchone()
        if not r:
            raise KeyError(item)
        if r["status"] not in ("PENDING", "RETURNED"):
            return _from_row(r)
        if same_person(r["proposed_by"], who):
            raise PermissionError("הפרדת תפקידים: מי שהציע לא יכול להחליט על אותה בקשה")
        status = {"approve": "APPROVED", "reject": "REJECTED", "return": "RETURNED"}[verdict]
        con.execute("UPDATE approvals SET status=?, reviewer=?, decided_at=? WHERE id=?",
                    (status, who[:80], time.strftime("%Y-%m-%dT%H:%M"), r["id"]))
        con.commit()
        return {**_from_row(con.execute("SELECT * FROM approvals WHERE id=?", (r["id"],)).fetchone()), "_decided": True}


def reset(path: Path | None = None, keep: Path | None = None) -> int:
    """Empty the approvals center (demo reset). The rows and their comments are written to `keep`
    first, so nothing a person decided is lost without a copy."""
    with _lock:
        con = _db(path)
        n = con.execute("SELECT COUNT(*) FROM approvals").fetchone()[0]
        if keep is not None:
            dump = {"approvals": [dict(r) for r in con.execute("SELECT * FROM approvals")],
                    "comments": [dict(r) for r in con.execute("SELECT * FROM comments")]}
            (Path(keep) / "approvals.json").write_text(json.dumps(dump, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        con.execute("DELETE FROM approvals")
        con.execute("DELETE FROM comments")
        con.execute("DELETE FROM sqlite_sequence WHERE name='approvals'")
        con.commit()
        return n
