"""Adoption and measured value screen (see adopt.py). Mounted by web.py when this module exists.

Read only. Every route is a GET for any signed-in role; nothing here writes a record, not even an audit line
(reading the audit log must not grow it).

Privacy: with a handful of users nobody is anonymous, so below engineer the answer carries no row about another
person at all (no names, no pseudonyms, no per-person times): totals, groups of 3 or more, and the person's own
row. adopt.view_for builds it as a whitelist. A role filter (?role=) narrows the engineer's list only; anyone else
gets the same totals with or without it. Adoption is measured to plan training, not to rate employees.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from . import adopt, auth
from .historian import open_ro

router = APIRouter(prefix="/api/adopt", tags=["adopt"])
ROLE_RX = "^(viewer|operator|engineer)$"


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _con():
    try:
        return open_ro()
    except FileNotFoundError as e:
        raise HTTPException(503, f"ה-Historian לא זמין: {e}")


def _adoption(u: dict, role: str | None) -> dict:
    eng = u.get("role") == "engineer"
    return adopt.view_for(adopt.adoption(role=role if eng else None), u)


@router.get("")
def overview(request: Request, role: str | None = Query(None, pattern=ROLE_RX)):
    """Everything the screen shows: adoption from the logs, and the value ledger."""
    a = _adoption(_user(request), role)
    con = _con()
    try:
        v = adopt.value(con, a)
    finally:
        con.close()
    return {"adoption": a, "value": v}


@router.get("/adoption")
def adoption(request: Request, role: str | None = Query(None, pattern=ROLE_RX)):
    return _adoption(_user(request), role)


@router.get("/value")
def value(request: Request):
    a = _adoption(_user(request), None)
    con = _con()
    try:
        return adopt.value(con, a)
    finally:
        con.close()
