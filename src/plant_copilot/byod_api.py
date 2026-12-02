"""Bring your own data: upload a historian export and run the plant analytics on it (see byod.py).

Mounted by web.py. The app's middleware already refuses /api/* without a signed-in user. Reading
the list, a preview or a report is open to every signed-in role; anything that writes (upload,
sample, analysis, removal) is for an engineer. Every write is in the audit log. No language model.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import auth, byod, governance

router = APIRouter(prefix="/api/byod", tags=["byod"])


class ColumnIn(BaseModel):
    column: str = Field(max_length=200)
    field: str = Field(max_length=40)
    unit: str | None = Field(default=None, max_length=20)
    train: str | None = Field(default=None, max_length=20)


class MappingIn(BaseModel):
    timestamp: str = Field(max_length=200)
    train_column: str | None = Field(default=None, max_length=200)
    status_column: str | None = Field(default=None, max_length=200)
    columns: list[ColumnIn] = Field(max_length=200)


class SampleIn(BaseModel):
    which: str = Field(default="clean", max_length=10)


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _engineer(request: Request, what: str) -> dict:
    u = _user(request)
    if u.get("role") != "engineer":
        raise HTTPException(403, f"{what}: מהנדס בלבד")
    return u


def _http(e: Exception) -> HTTPException:
    if isinstance(e, LookupError):
        return HTTPException(404, str(e))
    if isinstance(e, PermissionError):
        return HTTPException(403, str(e))
    return HTTPException(400, str(e))


@router.get("")
def list_uploads(request: Request):
    u = _user(request)
    return {"uploads": byod.list_uploads(), "max_mb": byod.MAX_BYTES // (1024 * 1024), "can_write": u.get("role") == "engineer",
            "samples": list(byod.SAMPLES)}


@router.get("/template.csv")
def template():
    return Response(byod.template_csv(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": 'attachment; filename="historian_template.csv"'})


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...)):
    u = _engineer(request, "העלאת קובץ")
    t0 = time.perf_counter()
    data = await file.read(byod.MAX_BYTES + 1)  # never more than the limit plus one byte in memory
    name = file.filename or ""
    try:
        pv = await run_in_threadpool(byod.save_upload, data, name, u)
    except (ValueError, LookupError) as e:
        governance.audit("byod_upload_refused", {"file": name[:80], "bytes": len(data), "by": u.get("name"), "why": str(e)},
                         None, "human", (time.perf_counter() - t0) * 1000)
        raise _http(e)
    governance.audit("byod_upload", {"id": pv["id"], "file": pv["meta"]["filename"], "bytes": len(data), "by": u.get("name")},
                     {"rows": pv["format"]["rows"], "columns": pv["format"]["columns"]}, "human", (time.perf_counter() - t0) * 1000)
    return pv


@router.post("/sample")
def sample(request: Request, body: SampleIn | None = None):
    u = _engineer(request, "טעינת קובץ דוגמה")
    t0 = time.perf_counter()
    try:
        pv = byod.save_sample((body.which if body else "clean"), u)
    except (ValueError, LookupError) as e:
        raise _http(e)
    governance.audit("byod_sample", {"id": pv["id"], "file": pv["meta"]["filename"], "by": u.get("name")},
                     {"rows": pv["format"]["rows"]}, "human", (time.perf_counter() - t0) * 1000)
    return pv


@router.get("/{upload_id}")
def get_preview(upload_id: str, request: Request):
    _user(request)
    try:
        return byod.preview(upload_id)
    except (ValueError, LookupError) as e:
        raise _http(e)


@router.post("/{upload_id}/analyse")
def analyse(upload_id: str, body: MappingIn, request: Request):
    u = _engineer(request, "ניתוח קובץ")
    t0 = time.perf_counter()
    try:
        r = byod.analyse(upload_id, body.model_dump(), u)
    except (ValueError, LookupError) as e:
        raise _http(e)
    governance.audit("byod_analyse", {"id": upload_id, "by": u.get("name"), "fields": sorted({c.field for c in body.columns})},
                     {"ran": [a["key"] for a in r["analyses"] if a["status"] != "not_run"],
                      "not_run": [a["key"] for a in r["analyses"] if a["status"] == "not_run"],
                      "findings": [f"{f['train']}:{f['kind']}" for f in r["anomalies"]]},
                     "human", (time.perf_counter() - t0) * 1000)
    return r


@router.get("/{upload_id}/report")
def get_report(upload_id: str, request: Request):
    _user(request)
    try:
        return byod.report(upload_id)
    except (ValueError, LookupError) as e:
        raise _http(e)


@router.delete("/{upload_id}")
def remove(upload_id: str, request: Request):
    u = _engineer(request, "העברת העלאה לגיבוי")
    try:
        dest = byod.delete(upload_id)
    except (ValueError, LookupError) as e:
        raise _http(e)
    governance.audit("byod_remove", {"id": upload_id, "by": u.get("name"), "moved_to": dest}, None, "human", 0)
    return {"id": upload_id, "moved_to": dest, "note": "התיקייה הועברה לגיבוי. שום דבר לא נמחק"}
