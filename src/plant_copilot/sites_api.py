"""Sites screen API: several plants of different kinds, side by side (see sites.py and wwtp.py).

Mounted by web.py by name. The app's middleware already refuses /api/* without a signed-in user. Reading is
open to every signed-in role; proposing the setpoint change is for an operator or an engineer, and becomes a
request in the approvals center (kind "setpoint"), where the proposer cannot approve it. While a request for
the change is open the approvals center returns it as a duplicate; once one is approved, proposing it again is
refused (409). Nothing here writes to a plant or sends anything to a control system. Every proposal is in the
audit log. No language model.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from . import approvals, auth, governance, guard, sites

router = APIRouter(prefix="/api/sites", tags=["sites"])


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _operator(request: Request, what: str) -> dict:
    u = _user(request)
    if not guard.role_ok(u.get("role"), "operator"):
        raise HTTPException(403, f"{what}: מפעיל או מהנדס")
    return u


@router.get("")
async def overview(request: Request):
    u = _user(request)
    out = await run_in_threadpool(sites.overview)
    return out | {"can_propose": guard.role_ok(u.get("role"), "operator")}


def _last_proposal() -> dict | None:
    """The newest setpoint request this screen made, and where it stands in the approvals center."""
    q = approvals.queue()
    mine = [x for x in q["pending"] + q["history"] if x.get("kind") == "setpoint" and x.get("ref") == sites.PROPOSAL_REF]
    if not mine:
        return None
    x = max(mine, key=lambda it: int(it["id"][3:]))
    return {"id": x["id"], "status": x["status"], "status_he": x["status_he"], "proposed_by": x.get("proposed_by"),
            "reviewer": x.get("reviewer"), "created": x.get("created"), "decided_at": x.get("decided_at")}


def _blocking(p: dict | None) -> str | None:
    """A request for the same change that is still open, or was approved: then the screen does not offer it again.
    Approval changes nothing in the model (the Hub never writes to the controller), so the finding stays on the
    screen; offering the identical change again would only make a duplicate."""
    if not p:
        return None
    if p["status"] == "APPROVED":
        return f"בקשה {p['id']} לשינוי הזה כבר אושרה. השינוי עצמו נעשה ידנית ב-SCADA, וה-Hub לא כותב לבקר"
    return None


@router.get("/wwtp")
async def wwtp_detail(request: Request):
    u = _user(request)
    out = await run_in_threadpool(sites.wwtp_detail)
    p = _last_proposal()
    return out | {"can_propose": guard.role_ok(u.get("role"), "operator"), "proposal": p, "proposal_block": _blocking(p)}


@router.post("/wwtp/propose")
def propose(request: Request):
    """Lower the night DO setpoint of site B: a request for a person, never a command."""
    u = _operator(request, "הצעת שינוי נקודת עבודה")
    t0 = time.perf_counter()
    block = _blocking(_last_proposal())
    if block:
        raise HTTPException(409, block)
    pr = sites.proposal()
    if not pr:
        raise HTTPException(409, "אין ממצא של אוורור יתר בחלון הזמן, ולכן אין מה להציע")
    r = approvals.create(pr["kind"], "מסך האתרים", u.get("name") or "?", pr["title"], pr["request"], pr["evidence"],
                         pr["risk"], pr["affected"], pr["action"], ref=pr["ref"])
    governance.audit("sites_setpoint_proposal", {"site": "B", "ref": pr["ref"], "by": u.get("name"), "item": r["id"],
                                                 "duplicate": bool(r.get("duplicate"))},
                     None, "human", (time.perf_counter() - t0) * 1000)
    return r | {k: pr[k] for k in ("title", "request", "evidence", "risk", "action", "affected", "saving", "effluent_risk")}
