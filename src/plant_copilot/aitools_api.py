"""AI tool selection and pilots screen (see aitools.py). Mounted by web.py when this module exists.

Reading and scoring are open to every signed-in role (scoring computes, it writes nothing). Submitting a pilot
decision is for an operator or an engineer: it becomes a request of kind `pilot` in the approvals center, where
an engineer who did not submit it decides. The request's ref is `pilot:<id>:<decision>:<gate date>`.
- While a request for the pilot is PENDING, submitting again returns that request (duplicate), with its own
  decision, which can differ from the one the rule gives now.
- RETURNED (an engineer sent it back): a new request may be submitted; it names the returned one.
- The same decision for the same gate was already APPROVED: refused (409).
The store is read directly (every pilot request, not the last 30 of the history). The decision is recomputed
here from the written rule, never taken from the page. Nothing here moves an initiative, buys a tool or contacts
a vendor. Every submission is in the audit log. No language model.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import aitools, approvals, auth, governance, guard

router = APIRouter(prefix="/api/aitools", tags=["aitools"])
ORIGIN = "מסך בחירת כלי AI ופיילוטים"


class ScoreIn(BaseModel):
    use_case: str = Field(min_length=1, max_length=40)
    weights: dict[str, Any] = Field(default_factory=dict, max_length=20)   # values checked in aitools.check_weights


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _operator(request: Request) -> dict:
    u = _user(request)
    if not guard.role_ok(u.get("role"), "operator"):
        raise HTTPException(403, "שליחת החלטת פיילוט: מפעיל או מהנדס")
    return u


def _requests(pid: str | None = None) -> list[dict]:
    """Every pilot request in the approvals store, newest first, read from the store itself."""
    con = approvals._db()
    try:
        rows = con.execute("SELECT id, status, ref, reviewer FROM approvals WHERE kind='pilot' AND ref LIKE ? ORDER BY id DESC",
                           (f"pilot:{pid}:%" if pid else "pilot:%",)).fetchall()
    finally:
        con.close()
    out = []
    for r in rows:
        parts = str(r["ref"]).split(":")
        if len(parts) < 3 or (pid and parts[1] != pid):
            continue
        out.append({"item": f"ap-{r['id']}", "pilot": parts[1], "status": r["status"],
                    "status_he": approvals.STATUS_HE.get(r["status"], r["status"]),
                    "decision": parts[2], "decision_he": aitools.DECISION_HE.get(parts[2], parts[2]),
                    "gate": parts[3] if len(parts) > 3 else None, "base": ":".join(parts[:4]), "reviewer": r["reviewer"]})
    return out


def _latest() -> dict:
    """The newest request per pilot, so the screen shows what already happened to it."""
    out: dict = {}
    for r in _requests():
        out.setdefault(r["pilot"], {k: r[k] for k in ("item", "status", "status_he", "decision", "decision_he", "gate", "reviewer")})
    return out


@router.get("")
def overview(request: Request, use_case: str = Query("classified_docs", min_length=1, max_length=40)):
    u = _user(request)
    try:
        out = aitools.overview(use_case)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0] if e.args else e))
    return out | {"can_propose": guard.role_ok(u.get("role"), "operator"), "proposals": _latest()}


@router.post("/score")
def score(body: ScoreIn, request: Request):
    """Recompute the weighted score with the page's weights. A read: nothing is stored."""
    _user(request)
    try:
        return aitools.evaluate(body.use_case, body.weights)
    except KeyError as e:
        raise HTTPException(404, str(e.args[0] if e.args else e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/pilots/{pid}/propose")
def propose(pid: str, request: Request):
    u = _operator(request)
    if len(pid) > 40 or ":" in pid or "%" in pid:
        raise HTTPException(404, "אין פיילוט כזה")
    t0 = time.perf_counter()
    try:
        pr = aitools.proposal(pid)
    except KeyError:
        raise HTTPException(404, "אין פיילוט כזה, או שהיוזמה כבר לא בשלב POC או פיילוט")
    reqs = _requests(pid)
    newest = reqs[0] if reqs else None
    extra: dict = {}
    if newest and newest["status"] == "PENDING":
        same = newest["decision"] == pr["decision"] and newest["gate"] == pr["gate"]
        r = {"id": newest["item"], "duplicate": True, "status": "PENDING",
             "note": f"כבר יש בקשה פתוחה לפיילוט הזה: {newest['item']}, '{newest['decision_he']}'"
                     + ("" if same else f". הכלל נותן עכשיו '{pr['decision_he']}': אחרי שמהנדס יחליט על הבקשה הפתוחה אפשר לשלוח את החדשה")}
        extra = {"open_decision": newest["decision"], "open_decision_he": newest["decision_he"], "rule_changed": not same}
    elif any(x["status"] == "APPROVED" and x["base"] == pr["ref"] for x in reqs):
        done = next(x for x in reqs if x["status"] == "APPROVED" and x["base"] == pr["ref"])
        raise HTTPException(409, f"ההחלטה '{pr['decision_he']}' לפיילוט הזה, לשער {aitools.dmy(pr['gate'])}, כבר אושרה בבקשה {done['item']}")
    else:
        same_ref = sum(x["base"] == pr["ref"] for x in reqs)
        ref = pr["ref"] if not same_ref else f"{pr['ref']}:{same_ref + 1}"   # a returned request keeps its ref: the new one is numbered
        evidence = list(pr["evidence"])
        if newest and newest["status"] == "RETURNED":
            evidence.append(f"מחליפה את {newest['item']} ('{newest['decision_he']}'), שהוחזרה לבדיקה")
            extra = {"replaces": newest["item"]}
        r = approvals.create("pilot", ORIGIN, u.get("name") or "?", pr["title"], pr["request"], evidence,
                             pr["risk"], pr["affected"], pr["action"], ref=ref)
    governance.audit("aitools_pilot_decision", {"pilot": pid, "decision": pr["decision"], "gate": pr["gate"], "by": u.get("name"),
                                                "item": r["id"], "duplicate": bool(r.get("duplicate"))},
                     None, "human", (time.perf_counter() - t0) * 1000)
    return r | {k: pr[k] for k in ("pilot", "decision", "decision_he", "gate", "title", "request", "evidence", "risk",
                                   "affected", "action", "reasons", "name")} | extra
