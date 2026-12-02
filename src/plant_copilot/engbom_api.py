"""Drawing to BOM and quote (see engbom.py). Mounted by web.py, which already refuses /api/* without a
signed-in user and turns away an upload from anyone but an engineer, or one over 6 MB, before the body is read.

Roles: every signed-in role reads (list, analysis, quote, CSV, the AI reading). Loading a sample drawing, sending
a quote for approval and running the AI reading of a sample: operator and above. Uploading (a DXF, or a scan for
the AI reading) and moving a drawing to DATA_DIR/engbom/_removed: engineer. Every write is in the audit log. A
quote goes to the approvals center as kind "quote"; whoever sent it cannot approve it.
The BOM, the checks and the quote are code only. The one model on this screen is the AI reading of a drawing
image (engbom_vision.py): it never feeds the BOM or the price.
"""

from __future__ import annotations

import time
from urllib.parse import quote

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import approvals, auth, engbom, engbom_vision, governance, guard

router = APIRouter(prefix="/api/engbom", tags=["engbom"])

try:  # demo reset: loaded drawings and AI readings move to the reset's backup folder
    from . import hub

    for _hook in (engbom.reset, engbom_vision.reset):
        if _hook not in hub.RESET_HOOKS:
            hub.RESET_HOOKS.append(_hook)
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


# ---------------------------------------------------------------- AI reading of a drawing image (engbom_vision.py)
# Declared before /{did}, so "vision" is never taken for a drawing id.
@router.get("/vision")
def vision_overview(request: Request):
    """Whether the model may be called now (and why not), what one reading sends, and the last scan."""
    u = _user(request)
    return engbom_vision.overview(u.get("role"))


@router.get("/vision/image/{key}")
def vision_image(key: str, request: Request):
    """The exact PNG a sample reading sends to the model (synthetic, from data/drawings)."""
    _user(request)
    if key not in engbom.SAMPLES:
        raise HTTPException(404, "אין שרטוט דוגמה כזה")
    p = engbom_vision.image_path(key)
    if not p.exists():
        raise HTTPException(404, f"התמונה חסרה ({p.name}). הרץ data/drawings/make_vision_images.py")
    return Response(p.read_bytes(), media_type="image/png", headers={"Cache-Control": "no-store"})


def _vision_refused(tool_args: dict, e: Exception, t0: float) -> HTTPException:
    """Audited, then the HTTP answer. Refused: the model was not called. ModelError: called, nothing kept."""
    if isinstance(e, engbom_vision.ModelError):  # the audit keeps args, not results: the cost goes in args
        governance.audit("engbom_vision_failed", {**tool_args, "why": str(e)[:200], "cost_usd": e.cost, "seconds": e.seconds},
                         None, "human", (time.perf_counter() - t0) * 1000)
        return HTTPException(502, f"{e} (עלות הקריאה: {e.cost:.4f}$)" if e.cost else str(e))
    code = e.code if isinstance(e, engbom_vision.Refused) else _http(e).status_code
    governance.audit("engbom_vision_refused", {**tool_args, "why": str(e)[:200]}, None, "human", (time.perf_counter() - t0) * 1000)
    return HTTPException(code, str(e))


async def _scan(request: Request, file: UploadFile) -> dict:
    """Flow B. It shares /api/engbom/upload (query kind=scan), so web.py's upload gate applies before the body
    is read: engineer only, Content-Length required, 6 MB at most."""
    u = _need(request, "engineer", "קריאת שרטוט סרוק ב-AI")
    t0 = time.perf_counter()
    data = await file.read(engbom.MAX_BYTES + 1)
    name = engbom.cut(file.filename or "", 80)
    args = {"file": name, "bytes": len(data), "by": u.get("name")}
    try:
        out = await run_in_threadpool(engbom_vision.scan, data, name, u)
    except (engbom_vision.Refused, engbom_vision.ModelError, ValueError, LookupError, RuntimeError) as e:
        raise _vision_refused(args, e, t0)
    except Exception as e:  # whatever a decoder throws on a hostile file: refused, audited, 400
        raise _vision_refused(args, ValueError(f"הקובץ לא נקרא כתמונה ({type(e).__name__})"), t0)
    res = {"model": out["run"].get("model"), "items": len(out["answer"]["items"]), "cost_usd": out["run"].get("cost_usd"),
           "seconds": out["run"].get("seconds"), "injection_flags": len(out["screen"]["matches"])}
    governance.audit("engbom_vision_scan", {**args, "kind": out["file"].get("kind"), "id": out["id"], **res}, res,
                     "human", (time.perf_counter() - t0) * 1000)
    return out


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
async def upload(request: Request, file: UploadFile = File(...), kind: str = "dxf"):
    if kind == "scan":  # a drawing image for the AI reading (PNG, JPEG or PDF), never a BOM
        return await _scan(request, file)
    if kind != "dxf":
        raise HTTPException(400, "kind: dxf או scan")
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


@router.get("/{did}/vision")
def get_vision(did: str, request: Request):
    """The AI reading of this drawing against its DXF: this server's last run, else the committed recording,
    else 'not run yet'. Every signed-in role reads it."""
    _user(request)
    _get(did)
    try:
        return engbom_vision.view(did)
    except (ValueError, LookupError) as e:
        raise _http(e)


@router.post("/{did}/vision")
def run_vision(did: str, request: Request):
    """Send the sample's PNG to the model and compare the answer with the DXF. Operator or engineer. Refused,
    with the reason, when the kill switch is on, the server is offline, there is no key, the daily budget is
    used up, or another reading is running."""
    u = _need(request, "operator", "קריאת השרטוט ב-AI")
    _get(did)
    t0 = time.perf_counter()
    args = {"id": did, "by": u.get("name")}
    try:
        out = engbom_vision.run_sample(did, u)
    except (engbom_vision.Refused, engbom_vision.ModelError, ValueError, LookupError, RuntimeError) as e:
        raise _vision_refused(args, e, t0)
    c, rec = (out.get("compare") or {}).get("counts", {}), out.get("record") or {}
    run = rec.get("run") or {}
    res = {"model": run.get("model"), "cost_usd": run.get("cost_usd"), "seconds": run.get("seconds"),
           **{k: c.get(k) for k in ("truth", "returned", "matched", "missed", "invented", "precision", "recall", "attr_errors")},
           "injection_flags": len((rec.get("screen") or {}).get("matches", []))}
    governance.audit("engbom_vision_run", {**args, "sample": out.get("sample"), **res}, res, "human", (time.perf_counter() - t0) * 1000)
    return out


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
