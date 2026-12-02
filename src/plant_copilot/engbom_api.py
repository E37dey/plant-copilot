"""Drawing to BOM and quote (see engbom.py). Mounted by web.py, which already refuses /api/* without a
signed-in user and turns away an upload from anyone but an engineer, or one over 6 MB, before the body is read.

Roles: every signed-in role reads (list, analysis, quote, CSV). Loading a sample drawing and sending a quote
for approval: operator and above. Uploading and moving a drawing to DATA_DIR/engbom/_removed: engineer. Every write is in the
audit log. A quote goes to the approvals center as kind "quote"; whoever sent it cannot approve it.
No language model anywhere on this path.
"""

from __future__ import annotations

import time
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import approvals, auth, engbom, governance, guard

router = APIRouter(prefix="/api/engbom", tags=["engbom"])

try:  # demo reset: loaded drawings move to the reset's backup folder
    from . import hub

    if engbom.reset not in hub.RESET_HOOKS:
        hub.RESET_HOOKS.append(engbom.reset)
except Exception:  # pragma: no cover  (the screen works without the reset hook)
    pass


class SampleIn(BaseModel):
    which: str = Field(default="dosing", max_length=20)


class QuoteIn(BaseModel):
    rate: float = Field(default=240)
    overhead_pct: float = Field(default=12)
    margin_pct: float = Field(default=15)


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _need(request: Request, role: str, what: str) -> dict:
    u = _user(request)
    if not guard.role_ok(u.get("role"), role):
        raise HTTPException(403, f"{what}: {'מהנדס בלבד' if role == 'engineer' else 'מפעיל או מהנדס'}")
    return u


def _http(e: Exception) -> HTTPException:
    if isinstance(e, LookupError):
        return HTTPException(404, str(e))
    if isinstance(e, PermissionError):
        return HTTPException(403, str(e))
    if isinstance(e, RuntimeError):
        return HTTPException(503, str(e))
    return HTTPException(400, str(e))


def _get(did: str) -> dict:
    try:
        return engbom.get(did)
    except (ValueError, LookupError, RuntimeError) as e:
        raise _http(e)
    except Exception as e:  # a stored file that no longer reads: a clear 400, never a 500
        raise HTTPException(400, f"השרטוט לא נקרא: {str(e)[:120]}")


def _quote(an: dict, rate: float, overhead_pct: float, margin_pct: float) -> dict:
    try:
        engbom.check_inputs(rate, overhead_pct, margin_pct)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return engbom.quote(an, rate, overhead_pct, margin_pct)


@router.get("")
def overview(request: Request):
    u = _user(request)
    role = u.get("role")
    cat = engbom.catalog()
    return {"drawings": engbom.list_drawings(), "samples": [{"key": k, "label": v[1], "file": v[0]} for k, v in engbom.SAMPLES.items()],
            "can_upload": role == "engineer", "can_load": guard.role_ok(role, "operator"), "can_send": guard.role_ok(role, "operator"),
            "max_mb": engbom.MAX_BYTES // (1024 * 1024), "defaults": cat["defaults"], "bounds": cat["bounds"],
            "reads": engbom.READS, "price_note": cat["_note"]}


@router.post("/sample")
def load_sample(request: Request, body: SampleIn | None = None):
    u = _need(request, "operator", "טעינת שרטוט לדוגמה")
    which = body.which if body else "dosing"
    t0 = time.perf_counter()
    try:
        an = engbom.save_sample(which, u)
    except (ValueError, LookupError, RuntimeError) as e:
        raise _http(e)
    governance.audit("engbom_sample", {"which": which, "id": an["id"], "existing": bool(an.get("existing")), "by": u.get("name")},
                     {"lines": an["counts"]["lines"]}, "human", (time.perf_counter() - t0) * 1000)
    return engbom.public(an)


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    u = _need(request, "engineer", "העלאת שרטוט")
    t0 = time.perf_counter()
    data = await file.read(engbom.MAX_BYTES + 1)  # never more than the limit plus one byte in memory
    name = file.filename or ""
    try:
        an = await run_in_threadpool(engbom.save_upload, data, name, u)
    except (ValueError, LookupError, RuntimeError) as e:
        governance.audit("engbom_upload_refused", {"file": name[:80], "bytes": len(data), "by": u.get("name"), "why": str(e)[:200]},
                         None, "human", (time.perf_counter() - t0) * 1000)
        raise _http(e)
    except Exception as e:  # whatever the parser throws on a hostile file: refused, audited, 400
        governance.audit("engbom_upload_refused", {"file": name[:80], "bytes": len(data), "by": u.get("name"),
                                                   "why": f"{type(e).__name__}"}, None, "human", (time.perf_counter() - t0) * 1000)
        raise HTTPException(400, "הקובץ לא נקרא כ-DXF")
    governance.audit("engbom_upload", {"id": an["id"], "file": an["meta"]["filename"], "bytes": len(data), "by": u.get("name"),
                                       "existing": bool(an.get("existing"))},
                     {"lines": an["counts"]["lines"], "items": an["counts"]["items"]}, "human", (time.perf_counter() - t0) * 1000)
    return engbom.public(an)


@router.get("/{did}")
def analysis(did: str, request: Request):
    _user(request)
    return engbom.public(_get(did))


@router.get("/{did}/quote")
def get_quote(did: str, request: Request, rate: float = 240, overhead_pct: float = 12, margin_pct: float = 15):
    _user(request)
    return _quote(_get(did), rate, overhead_pct, margin_pct)


@router.get("/{did}/bom.csv")
def get_csv(did: str, request: Request):
    _user(request)
    an = _get(did)
    raw = an["title"]["dwg_no"] or "drawing"
    raw = (raw + (f"_rev_{an['title']['rev']}" if an["title"]["rev"] else ""))[:80]
    # header values are latin-1: an ASCII fallback name, and the real one (Hebrew included) as RFC 5987 filename*
    ascii_name = "".join(c if (c.isascii() and (c.isalnum() or c in "-_")) else "_" for c in raw).strip("_") or "drawing"
    utf8_name = "".join(c if (c.isalnum() or c in "-_") else "_" for c in raw)
    cd = f"attachment; filename=\"{ascii_name}_BOM.csv\"; filename*=UTF-8''{quote(utf8_name + '_BOM.csv', safe='')}"
    return Response("﻿" + engbom.bom_csv(an), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": cd})


@router.post("/{did}/request")
def send_for_approval(did: str, request: Request, body: QuoteIn):
    """The quote goes to the approvals center. Totals are recomputed here, never taken from the page. While a
    request for the same file waits, a second send creates nothing: the answer carries the numbers that are
    waiting, and says that the new numbers were not saved."""
    u = _need(request, "operator", "שליחת הצעה לאישור")
    an = _get(did)
    q = _quote(an, body.rate, body.overhead_pct, body.margin_pct)
    p = engbom.request_payload(an, q)
    out = approvals.create("quote", "משרטוט לכתב כמויות", u["name"], p["title"], p["request"], p["evidence"], p["risk"],
                           p["affected"], p["action"], ref=p["ref"])
    dup = bool(out.get("duplicate"))
    governance.audit("engbom_quote_request", {"id": did, "dwg": an["title"]["dwg_no"], "rev": an["title"]["rev"], "by": u["name"],
                                              "inputs": q["inputs"], "duplicate": dup},
                     {"approval": out["id"], "total_before_vat": q["totals"]["total_before_vat"], "unpriced": len(q["unpriced"])},
                     "human", 0)
    if not dup:
        engbom.record_request(out["id"], q, p)
        return {**out, "title": p["title"], "request": p["request"], "evidence": p["evidence"], "risk": p["risk"], "action": p["action"],
                "inputs": q["inputs"], "totals": q["totals"], "unpriced": len(q["unpriced"]), "open_checks": len(q["open_checks"])}
    stored = engbom.sent_request(out["id"])
    if stored is None:  # sent before this record existed: what the approvals center holds
        row = next((x for x in approvals.queue()["pending"] if x["id"] == out["id"]), {})
        stored = {"inputs": None, "totals": None, "unpriced": None, "open_checks": None, "title": row.get("title", ""),
                  "request": row.get("request", ""), "evidence": row.get("evidence", []), "risk": row.get("risk", ""),
                  "action": row.get("action", "")}
    same = stored.get("inputs") == q["inputs"]
    return {**out, **stored, "duplicate": True, "same_inputs": same,
            "not_saved": None if same else {"inputs": q["inputs"], "totals": q["totals"]},
            "note": ("כבר ממתינה בקשה לשרטוט הזה. לא נוצרה בקשה שנייה." if same else
                     "כבר ממתינה בקשה לשרטוט הזה, עם המספרים שמוצגים כאן. המספרים החדשים לא נשמרו. "
                     "כדי לשלוח אותם, המהנדס מחזיר את הבקשה הממתינה או דוחה אותה, ואז שולחים שוב.")}


@router.delete("/{did}")
def remove(did: str, request: Request):
    u = _need(request, "engineer", "העברת שרטוט לגיבוי")
    try:
        dest = engbom.delete(did)
    except (ValueError, LookupError) as e:
        raise _http(e)
    governance.audit("engbom_remove", {"id": did, "by": u.get("name"), "moved_to": dest}, None, "human", 0)
    return {"id": did, "moved_to": dest, "note": "השרטוט הועבר לתיקיית הגיבוי בתוך תיקיית הנתונים. שום דבר לא נמחק"}
