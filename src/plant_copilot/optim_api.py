"""Forecast and optimisation screen API (see optim.py). Mounted by web.py when this module exists.

Reading is open to every signed-in role. Sending an operating pattern for one tariff pattern (season x day type, with
one history day as the example) to the approvals center is for an operator or an engineer; it becomes a request of
kind `schedule` with ref `schedule:<pattern>`, which an engineer who did not propose it decides. Nothing
here changes the plant, writes to a controller or sets a flow. Every proposal is in the audit log. No language model.
"""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from . import approvals, auth, governance, guard, optim
from .historian import open_ro

router = APIRouter(prefix="/api/optim", tags=["optim"])
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class ProposeIn(BaseModel):
    day: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _operator(request: Request) -> dict:
    u = _user(request)
    if not guard.role_ok(u.get("role"), "operator"):
        raise HTTPException(403, "שליחת דפוס הפעלה לאישור: מפעיל או מהנדס")
    return u


def _con():
    try:
        return open_ro()
    except FileNotFoundError as e:
        raise HTTPException(503, f"ה-Historian לא זמין: {e}")


def _proposal_state(ref: str | None) -> dict | None:
    """The newest schedule request for this tariff pattern (season x day type) and where it stands."""
    if not ref:
        return None
    q = approvals.queue()
    mine = [x for x in q["pending"] + q["history"] if x.get("kind") == "schedule" and x.get("ref") == ref]
    if not mine:
        return None
    x = max(mine, key=lambda it: int(str(it["id"])[3:]) if str(it["id"])[3:].isdigit() else 0)
    return {"id": x["id"], "status": x["status"], "status_he": x.get("status_he"), "proposed_by": x.get("proposed_by")}


def _overview(day: str | None) -> dict:
    con = _con()
    try:
        return optim.overview(con, day)
    except KeyError:
        raise HTTPException(404, "היום הזה אינו יום מלא ב-Historian")
    finally:
        con.close()


@router.get("")
async def overview(request: Request, day: str | None = Query(None)):
    u = _user(request)
    if day is not None and not _DAY.match(day):
        raise HTTPException(422, "תאריך בפורמט YYYY-MM-DD")
    out = await run_in_threadpool(_overview, day)
    ref = (out.get("pattern") or {}).get("ref") if out.get("available") else None
    return out | {"can_propose": guard.role_ok(u.get("role"), "operator"), "proposal": _proposal_state(ref)}


@router.get("/forecast")
async def forecast(request: Request, train: str = Query("A", pattern="^[AB]$"),
                   signal: str = Query("vib", pattern="^(vib|bearing)$")):
    _user(request)

    def run():
        con = _con()
        try:
            return optim.forecast(con, train, signal)
        finally:
            con.close()
    try:
        return await run_in_threadpool(run)
    except KeyError:
        raise HTTPException(404, "אין אות כזה")


@router.post("/propose")
def propose(body: ProposeIn, request: Request):
    """Send an operating pattern for the tariff pattern of a day (season x day type), with that day as the example,
    to the approvals center: a request for a person, never a command."""
    u = _operator(request)
    t0 = time.perf_counter()
    con = _con()
    try:
        pr = optim.proposal(con, body.day)
    except KeyError:
        raise HTTPException(404, "היום הזה אינו יום מלא ב-Historian")
    except ValueError as e:
        raise HTTPException(409, str(e))
    finally:
        con.close()
    st = _proposal_state(pr["ref"])
    if st and st["status"] == "APPROVED":
        raise HTTPException(409, f"בקשה {st['id']} לדפוס ההפעלה של {pr['pattern']['label_he']} כבר אושרה. הפיילוט עצמו "
                                 "ידני, וה-Hub לא כותב לבקר")
    r = approvals.create(pr["kind"], "מסך חיזוי ואופטימיזציה", u.get("name") or "?", pr["title"], pr["request"],
                         pr["evidence"], pr["risk"], pr["affected"], pr["action"], ref=pr["ref"])
    governance.audit("optim_schedule_proposal", {"day": pr["day"], "pattern": pr["pattern"]["key"], "by": u.get("name"),
                                                 "item": r["id"], "saving_ils": pr["saving_ils"],
                                                 "duplicate": bool(r.get("duplicate"))},
                     None, "human", (time.perf_counter() - t0) * 1000)
    return r | {k: pr[k] for k in ("title", "request", "evidence", "risk", "action", "affected", "day", "pattern",
                                   "saving_ils", "saving_pct", "shifted_m3", "annual_range_ils", "annual_label",
                                   "segments")}
