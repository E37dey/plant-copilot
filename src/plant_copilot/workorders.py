"""Work orders: the AI may only PROPOSE. A person approves in the dashboard.

Proposals live in a separate small database (not the historian). On approval
the order is pushed to Airtable when AIRTABLE_TOKEN and AIRTABLE_BASE_ID are
set; otherwise it stays local and the dashboard says so.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import config

_lock = threading.Lock()
SCHEMA = """CREATE TABLE IF NOT EXISTS work_orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, source TEXT, train TEXT, kind TEXT,
  title TEXT, details TEXT, priority TEXT, status TEXT, decided_by TEXT, decided_at TEXT,
  airtable_id TEXT, airtable_error TEXT, proposed_by TEXT, review TEXT)"""
OPEN_DAYS = 14  # an approved order counts as open in the CMMS this long: no new one for the same issue


def _db(path: Path | None = None) -> sqlite3.Connection:
    p = Path(path or (config.DATA_DIR / "workorders.db"))
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(p, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute(SCHEMA)
    cols = {r[1] for r in con.execute("PRAGMA table_info(work_orders)")}
    for c in ("proposed_by", "review"):  # older databases
        if c not in cols:
            con.execute(f"ALTER TABLE work_orders ADD COLUMN {c} TEXT")
    return con


def propose(train: str, kind: str, title: str, details: str, priority: str = "medium",
            source: str = "ai", proposed_by: str | None = None, path: Path | None = None) -> dict:
    with _lock:
        con = _db(path)
        dup = open_duplicate(con, train, kind)
        if dup:
            return {"id": dup["id"], "status": dup["status"], "duplicate": True,
                    "note": f"כבר קיימת הזמנה פתוחה לאותו נושא (#{dup['id']}). לא נפתחה כפולה."}
        cur = con.execute(
            "INSERT INTO work_orders (created, source, train, kind, title, details, priority, status, proposed_by) "
            "VALUES (?,?,?,?,?,?,?,'PENDING',?)",
            (time.strftime("%Y-%m-%dT%H:%M"), source, train, kind, title[:200], details[:2000], priority,
             (proposed_by or "")[:80] or None))
        con.commit()
        return {"id": cur.lastrowid, "status": "PENDING",
                "note": "ההצעה ממתינה לאישור של מהנדס התפעול בדשבורד. שום דבר לא בוצע."}


def open_duplicate(con: sqlite3.Connection, train: str, kind: str, exclude: int | None = None):
    """A pending order, or one approved in the last OPEN_DAYS, for the same train and kind."""
    since = time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - OPEN_DAYS * 86400))
    return con.execute("SELECT id, status FROM work_orders WHERE train=? AND kind=? AND id!=? AND "
                       "(status IN ('PENDING','RETURNED') OR (status='APPROVED' AND decided_at>=?)) ORDER BY id DESC",
                       (train, kind, exclude or -1, since)).fetchone()


def has_open(train: str, kind: str, exclude: int | None = None, path: Path | None = None) -> dict | None:
    r = open_duplicate(_db(path), train, kind, exclude)
    return dict(r) if r else None


def set_review(order_id: int, review: dict, path: Path | None = None) -> None:
    with _lock:
        con = _db(path)
        con.execute("UPDATE work_orders SET review=? WHERE id=?", (json.dumps(review, ensure_ascii=False), order_id))
        con.commit()


def list_orders(status: str | None = None, path: Path | None = None) -> list[dict]:
    con = _db(path)
    sql, args = "SELECT * FROM work_orders", ()
    if status:
        sql, args = sql + " WHERE status=?", (status,)
    out = []
    for r in con.execute(sql + " ORDER BY id DESC LIMIT 50", args):
        d = dict(r)
        d["review"] = json.loads(d["review"]) if d.get("review") else None
        out.append(d)
    return out


def decide(order_id: int, approve: bool, who: str, path: Path | None = None) -> dict:
    with _lock:
        con = _db(path)
        r = con.execute("SELECT * FROM work_orders WHERE id=?", (order_id,)).fetchone()
        if not r:
            raise KeyError(order_id)
        if r["status"] not in ("PENDING", "RETURNED"):  # a returned order can be decided again
            return dict(r)
        if r["proposed_by"] and who and (r["proposed_by"] == who or who in r["proposed_by"]):  # also "AI לבקשת <who>"
            raise PermissionError("הפרדת תפקידים: מי שהציע את ההזמנה לא יכול גם לאשר או לדחות אותה")
        status = "APPROVED" if approve else "REJECTED"
        con.execute("UPDATE work_orders SET status=?, decided_by=?, decided_at=? WHERE id=?",
                    (status, who[:80], time.strftime("%Y-%m-%dT%H:%M"), order_id))
        con.commit()
        if approve:
            from .cmms import SapPmCMMS

            sap = SapPmCMMS()
            if cmms_mode() == "demo":  # recordings and rehearsals: nothing leaves the machine
                at_id, err = push_demo(dict(r), who)
            else:
                at_id, err = sap.push(dict(r), who) if sap.enabled() else push_airtable(dict(r), who)
            con.execute("UPDATE work_orders SET airtable_id=?, airtable_error=? WHERE id=?", (at_id, err, order_id))
            con.commit()
        return dict(con.execute("SELECT * FROM work_orders WHERE id=?", (order_id,)).fetchone())


def cmms_mode() -> str:
    """Where approved orders go: 'demo' (local outbox file, PLANT_CMMS=demo), 'sap', 'airtable' or 'local'."""
    import os

    from .cmms import SapPmCMMS

    if os.environ.get("PLANT_CMMS") == "demo":
        return "demo"
    return "sap" if SapPmCMMS().enabled() else "airtable" if airtable_enabled() else "local"


def push_demo(order: dict, who: str) -> tuple[str | None, str | None]:
    """A stand-in CMMS for demos: appends the order to data/cmms_outbox.jsonl and returns an id."""
    p = Path(config.DATA_DIR) / "cmms_outbox.jsonl"
    n = sum(1 for _ in p.open(encoding="utf-8")) + 1 if p.exists() else 1
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"id": f"DEMO-{n:04d}", "order": order["id"], "title": order["title"], "train": order["train"],
                            "approved_by": who, "at": time.strftime("%Y-%m-%dT%H:%M")}, ensure_ascii=False) + "\n")
    return f"DEMO-{n:04d}", None


def return_for_review(order_id: int, who: str, path: Path | None = None) -> dict:
    """Send a pending order back to its proposer for more evidence. It stays open (no duplicate)."""
    with _lock:
        con = _db(path)
        r = con.execute("SELECT * FROM work_orders WHERE id=?", (order_id,)).fetchone()
        if not r:
            raise KeyError(order_id)
        if r["status"] != "PENDING":
            return dict(r)
        if r["proposed_by"] and who and (r["proposed_by"] == who or who in r["proposed_by"]):
            raise PermissionError("הפרדת תפקידים: מי שהציע את ההזמנה לא יכול להחליט עליה")
        con.execute("UPDATE work_orders SET status='RETURNED', decided_by=?, decided_at=? WHERE id=?",
                    (who[:80], time.strftime("%Y-%m-%dT%H:%M"), order_id))
        con.commit()
        return dict(con.execute("SELECT * FROM work_orders WHERE id=?", (order_id,)).fetchone())


def airtable_enabled() -> bool:
    return bool(config.AIRTABLE_TOKEN and config.AIRTABLE_BASE)


def push_airtable(order: dict, who: str) -> tuple[str | None, str | None]:
    if not airtable_enabled():
        return None, "Airtable לא מחובר: ההזמנה נשמרה מקומית"
    url = f"https://api.airtable.com/v0/{config.AIRTABLE_BASE}/{urllib.request.quote(config.AIRTABLE_TABLE)}"
    body = {"records": [{"fields": {
        "Title": order["title"], "Train": order["train"], "Kind": order["kind"],
        "Priority": order["priority"], "Details": order["details"], "Status": "Approved",
        "Approved by": who, "Source": "Plant Copilot", "Local ID": order["id"]}}],
        "typecast": True}
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"), method="POST",
                                 headers={"Authorization": f"Bearer {config.AIRTABLE_TOKEN}",
                                          "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.load(resp)
        return data["records"][0]["id"], None
    except urllib.error.HTTPError as e:  # keep the approval; report what Airtable said
        try:
            msg = json.loads(e.read().decode("utf-8")).get("error", {})
            msg = msg.get("type", "") + ": " + msg.get("message", "") if isinstance(msg, dict) else str(msg)
        except Exception:
            msg = str(e)
        return None, f"Airtable {e.code}: {msg[:200]}"
    except Exception as e:
        return None, f"Airtable: {type(e).__name__}: {str(e)[:150]}"
