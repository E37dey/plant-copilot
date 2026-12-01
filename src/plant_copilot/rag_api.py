"""HTTP API of the engineering document search: catalog, search, ask, page preview.

Mounted by web.py with app.include_router(rag_api.router). The app's middleware
already refuses /api/* without a signed-in user; here the role only decides
which documents are visible (viewer and operator up to internal, engineer also
confidential). Every search, question and page view is written to the audit log.
"""

from __future__ import annotations

import time

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

from . import auth, docs_rag, governance

router = APIRouter(prefix="/api/docs", tags=["docs"])


class AskIn(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    tag: str | None = Field(default=None, max_length=40)


def _user(request: Request) -> dict:
    return auth.who(request.headers.get("authorization"))


def _caller(u: dict) -> str:
    return f"rag:{u.get('name') or u.get('id') or 'אורח'}"


def _doc_error(e: Exception) -> HTTPException:
    return HTTPException(403 if isinstance(e, PermissionError) else 404, str(e))


@router.get("")
def list_docs(request: Request):
    """Documents the signed-in role may see."""
    u = _user(request)
    return {"role": u["role"], "max_level": docs_rag.max_level(u["role"]), "documents": docs_rag.catalog(u["role"])}


@router.get("/search")
def search(request: Request, q: str = "", tag: str | None = None, k: int = 5):
    u = _user(request)
    q = q.strip()
    if not 2 <= len(q) <= 500:
        raise HTTPException(400, "צריך שאילתה של 2 עד 500 תווים")
    t0 = time.perf_counter()
    r = docs_rag.search(q, role=u["role"], tag=tag or None, k=max(1, min(k, 10)))
    for x in r["results"]:
        x.pop("text", None)  # the snippet is enough for a list; the full page is one click away
    governance.audit("docs_search", {"q": q, "tag": tag, "role": u["role"]},
                     {"found": r["found"], "hits": [f"{x['doc']} p.{x['page']}" for x in r["results"]]},
                     _caller(u), (time.perf_counter() - t0) * 1000)
    return r


_ANSWERS: dict = {}  # (question, role, tag, library version) -> (time, answer). The same question within 30 minutes is free.
CACHE_SECONDS = 1800


@router.post("/ask")
def ask(body: AskIn, request: Request):
    u = _user(request)
    t0 = time.perf_counter()
    key = (" ".join(body.question.split()), u["role"], body.tag, docs_rag._signature())
    hit = _ANSWERS.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        r = dict(hit[1], cached=True, cost_usd=0.0)
    else:
        r = docs_rag.answer(body.question, role=u["role"], tag=body.tag, user=u.get("name") or "api")
        if r.get("model") not in (None, "ללא") or r.get("found") is False:  # keep real answers and clear refusals
            _ANSWERS[key] = (time.time(), r)
    governance.audit("docs_ask", {"question": body.question[:300], "tag": body.tag, "role": u["role"]},
                     {"found": r["found"], "grounded": r["grounded"], "model": r["model"],
                      "citations": [f"{c['doc']} p.{c['page']}" for c in r["citations"]]},
                     _caller(u), (time.perf_counter() - t0) * 1000)
    return r


@router.get("/{doc_id}/page/{n}.png")
def page_png(doc_id: str, n: int, request: Request):
    u = _user(request)
    t0 = time.perf_counter()
    try:
        png = docs_rag.page_png(doc_id, n, role=u["role"])
    except (LookupError, PermissionError) as e:
        raise _doc_error(e)
    governance.audit("docs_page", {"doc": doc_id, "page": n, "format": "png", "role": u["role"]}, None,
                     _caller(u), (time.perf_counter() - t0) * 1000)
    return Response(png, media_type="image/png", headers={"Cache-Control": "private, max-age=300"})


@router.get("/{doc_id}/page/{n}")
def page_text(doc_id: str, n: int, request: Request):
    u = _user(request)
    t0 = time.perf_counter()
    try:
        r = docs_rag.page(doc_id, n, role=u["role"])
    except (LookupError, PermissionError) as e:
        raise _doc_error(e)
    governance.audit("docs_page", {"doc": doc_id, "page": n, "format": "text", "role": u["role"]}, None,
                     _caller(u), (time.perf_counter() - t0) * 1000)
    return r


@router.post("/upload")
async def upload(request: Request, file: UploadFile = File(...), title: str = Form("")):
    """An engineer adds a PDF to the library. It is indexed on the next search, as internal."""
    import json as _json
    import re as _re

    u = _user(request)
    if u.get("role") != "engineer":
        raise HTTPException(403, "העלאת מסמך: מהנדס בלבד")
    data = await file.read()
    if not data.startswith(b"%PDF") or len(data) > 15 * 1024 * 1024:
        raise HTTPException(400, "רק PDF, עד 15MB")
    d = docs_rag.docs_dir()
    (d / "uploads").mkdir(parents=True, exist_ok=True)
    cat_p = d / "catalog.json"
    cat = _json.loads(cat_p.read_text(encoding="utf-8"))
    items = cat["documents"] if isinstance(cat, dict) else cat
    n = 1 + sum(1 for x in items if str(x["id"]).startswith("UP-"))
    doc_id = f"UP-{n:03d}"
    safe = _re.sub(r"[^A-Za-z0-9._-]", "_", file.filename or "doc.pdf")[:60]
    (d / "uploads" / f"{doc_id}_{safe}").write_bytes(data)
    items.append({"id": doc_id, "title": (title or file.filename or doc_id)[:120], "doc_type": "upload", "tags": [],
                  "level": "internal", "revision": "-", "date": time.strftime("%Y-%m-%d"), "language": "?",
                  "file": f"uploads/{doc_id}_{safe}", "synthetic": False, "uploaded_by": u.get("name")})
    cat_p.write_text(_json.dumps(cat, ensure_ascii=False, indent=1), encoding="utf-8")
    governance.audit("docs_upload", {"doc": doc_id, "bytes": len(data), "by": u.get("name")}, None, _caller(u), 0)
    return {"id": doc_id, "note": "המסמך נוסף למאגר ויאונדקס בחיפוש הבא"}
