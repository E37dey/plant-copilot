"""Chemicals, lab and membranes screen (see chem.py). Mounted by web.py when this module exists.

Reading is open to every signed-in role. Proposing a dosing change is for an operator or an engineer;
it becomes a request of kind `dosing` in the approvals center, where an engineer who did not propose it
decides. Nothing here changes the plant or reaches a dosing pump. Every proposal is in the audit log.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from . import approvals, auth, chem, governance, guard
from .historian import open_ro

router = APIRouter(prefix="/api/chem", tags=["chem"])


class ProposeIn(BaseModel):
    chemical: str = Field(pattern="^(antiscalant|coagulant|sbs)$")


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _operator(request: Request) -> dict:
    u = _user(request)
    if not guard.role_ok(u.get("role"), "operator"):
        raise HTTPException(403, "הצעת שינוי מינון: מפעיל או מהנדס")
    return u


def _con():
    try:
        return open_ro()
    except FileNotFoundError as e:
        raise HTTPException(503, f"ה-Historian לא זמין: {e}")


def _proposals() -> dict:
    """The latest dosing request per chemical, so the screen shows what already happened to it."""
    out = {}
    q = approvals.queue()
    for it in q["pending"] + q["history"]:
        if it.get("kind") != "dosing" or not str(it.get("ref", "")).startswith("dosing:"):
            continue
        cid = it["ref"].split(":", 1)[1]
        if cid not in out:  # pending first, then the most recent decision
            out[cid] = {"item": it["id"], "status": it["status"], "status_he": it.get("status_he"), "title": it["title"]}
    return out


@router.get("")
def overview(request: Request, days: int = Query(30, ge=7, le=90)):
    u = _user(request)
    con = _con()
    try:
        out = chem.overview(con, days)
    finally:
        con.close()
    return out | {"can_propose": guard.role_ok(u.get("role"), "operator"), "proposals": _proposals()}


@router.get("/lab")
def lab(request: Request, days: int = Query(30, ge=7, le=90)):
    _user(request)
    con = _con()
    try:
        return chem.lab_view(con, days)
    finally:
        con.close()


@router.get("/dosing")
def dosing(request: Request, days: int = Query(30, ge=7, le=90)):
    _user(request)
    con = _con()
    try:
        return chem.dosing(con, days)
    finally:
        con.close()


@router.get("/membranes")
def membranes(request: Request):
    _user(request)
    con = _con()
    try:
        return chem.membranes(con)
    finally:
        con.close()


@router.post("/propose")
def propose(body: ProposeIn, request: Request):
    u = _operator(request)
    t0 = time.perf_counter()
    con = _con()
    try:
        pr = chem.proposal(con, body.chemical)
    except ValueError as e:
        raise HTTPException(409, str(e))
    finally:
        con.close()
    r = approvals.create("dosing", "מסך כימיקלים ומעבדה", u["name"], pr["title"], pr["request"], pr["evidence"],
                         pr["risk"], pr["affected"], pr["action"], ref=pr["ref"])
    governance.audit("chem_dosing_proposal", {"chemical": body.chemical, "by": u["name"], "item": r["id"],
                                              "from_mg_l": pr["from_mg_l"], "to_mg_l": pr["to_mg_l"],
                                              "duplicate": bool(r.get("duplicate"))},
                     None, "human", (time.perf_counter() - t0) * 1000)
    return r | {k: pr[k] for k in ("title", "request", "evidence", "risk", "action", "affected", "chemical",
                                   "from_mg_l", "to_mg_l", "diff_ils_month", "diff_kg_month", "under_risk")}
