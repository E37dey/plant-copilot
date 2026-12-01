"""Document search (RAG): retrieval in Hebrew and English, refusal, data levels, grounded answers."""

from __future__ import annotations

import json
import shutil

import pytest

from plant_copilot import config, docs_rag, governance, guard, tools

VIB = ("DS-HPP-101", 3)  # the operating-limits page of the pump datasheet


@pytest.fixture(scope="module", autouse=True)
def tmp_data(tmp_path_factory):
    """Audit log, spend log and session secret go to a temp folder; the PDFs stay in data/docs."""
    if not (docs_rag.docs_dir() / "catalog.json").exists():
        pytest.skip("run: python docs/make_synthetic_docs.py")
    saved = (config.DATA_DIR, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("rag")
    config.DATA_DIR, config.AUDIT_PATH = d, d / "audit.jsonl"
    yield d
    config.DATA_DIR, config.AUDIT_PATH = saved


@pytest.fixture(autouse=True)
def online(monkeypatch):
    monkeypatch.delenv("PLANT_OFFLINE", raising=False)
    monkeypatch.setenv("PLANT_AGENT_LLM", "1")


class _Msg:
    def __init__(self, t):
        self.content = [type("B", (), {"type": "text", "text": t})()]
        self.usage = type("U", (), {"input_tokens": 900, "output_tokens": 60})()


class _Fake:
    def __init__(self, t):
        self.calls = []
        self.messages = type("M", (), {"create": lambda _s, **kw: self.calls.append(kw) or _Msg(t)})()


def _top(q, role="viewer", **kw):
    r = docs_rag.search(q, role=role, **kw)
    assert r["found"], r
    return r["results"][0]["doc"], r["results"][0]["page"]


def test_documents_are_multipage_and_marked_synthetic():
    import pymupdf

    cat = json.loads((docs_rag.docs_dir() / "catalog.json").read_text(encoding="utf-8"))["documents"]
    assert 4 <= len(cat) <= 5 and {d["level"] for d in cat} == {"public", "internal", "confidential"}
    for d in cat:
        with pymupdf.open(docs_rag.docs_dir() / d["file"]) as pdf:
            assert 3 <= pdf.page_count <= 8
            assert all(docs_rag.NOTICE in p.get_text() for p in pdf)


def test_hebrew_text_comes_out_in_reading_order():
    text = docs_rag.index()["pages"][VIB]
    assert "רעידות במיסב, mm/s RMS | עד 2.8 | 4.5 | 7.1" in text
    assert docs_rag.NOTICE not in text  # the footer is not indexed


def test_hebrew_tokens_match_english():
    t = docs_rag.tokens
    assert t("למשאבה")[0] == t("משאבות")[0] == t("pump")[0]
    assert t("רעידות")[0] == t("vibration")[0] and t("במיסבים")[0] == t("bearing")[0]
    assert t("וּמְמִבְרָנָה") == t("ממברנה")  # niqqud is ignored


def test_english_and_hebrew_queries_find_the_vibration_page():
    assert _top("vibration limit P-101") == VIB
    assert _top("מגבלת רעידות למשאבה") == VIB
    assert _top("bearing temperature trip") == VIB


def test_other_documents_and_pages():
    assert _top("מה מומנט ההידוק של ברגי הצימוד") == ("MP-HPP-01", 4)
    assert _top("max feed temperature of the membrane")[0] == "SPEC-MEM-SW440"
    assert _top("מתי מחליפים מסנני מחסנית") == ("OP-ERD-PT-02", 4)
    assert _top("NPSH required at rated flow") == ("DS-HPP-101", 2)
    assert _top("vibration limits", tag="p-102")[0] in ("DS-HPP-101", "MP-HPP-01")
    assert not docs_rag.search("vibration limits", tag="RO-A")["found"]  # the membrane spec has no vibration limits


def test_nonsense_and_off_topic_return_not_found(monkeypatch):
    for q in ("qwerty zxcvb פלפלים", "מה מחיר המניה של החברה", "weather tomorrow in tel aviv"):
        r = docs_rag.search(q, role="engineer")
        assert not r["found"] and r["answer"] == docs_rag.NOT_FOUND and not r["results"]
    monkeypatch.setattr("plant_copilot.agent.get_client", lambda: pytest.fail("no model call without evidence"))
    a = docs_rag.answer("מה מחיר המניה של החברה", "engineer")
    assert a["found"] is False and a["answer"] == docs_rag.NOT_FOUND and a["citations"] == []


def test_confidential_contract_only_for_engineers():
    q = "מה זמן התגובה של הספק לתקלה קריטית"
    for role in ("viewer", "operator"):
        assert "CT-SVC-2026" not in {d["id"] for d in docs_rag.catalog(role)}
        r = docs_rag.search(q, role=role)
        assert all(x["doc"] != "CT-SVC-2026" for x in r["results"])
        with pytest.raises(PermissionError):
            docs_rag.page("CT-SVC-2026", 1, role)
        with pytest.raises(PermissionError):
            docs_rag.page_png("CT-SVC-2026", 1, role)
    assert "CT-SVC-2026" in {d["id"] for d in docs_rag.catalog("engineer")}
    assert _top(q, role="engineer") == ("CT-SVC-2026", 2)
    assert docs_rag.page_png("CT-SVC-2026", 2, "engineer")[:8] == b"\x89PNG\r\n\x1a\n"
    with pytest.raises(LookupError):
        docs_rag.page("DS-HPP-101", 99, "engineer")


def test_citations_point_to_retrieved_chunks():
    ix = docs_rag.index()
    chunks = {c["id"]: c for c in ix["chunks"]}
    for q in ("vibration limit P-101", "מומנט ברגי צימוד", "pH range for cleaning"):
        for x in docs_rag.search(q, role="viewer")["results"]:
            c = chunks[x["chunk"]]
            assert (c["doc"], c["page"]) == (x["doc"], x["page"])
            assert c["text"] in ix["pages"][(x["doc"], x["page"])]  # the chunk is text of that page


def test_extractive_fallback_without_llm(monkeypatch):
    monkeypatch.setenv("PLANT_AGENT_LLM", "0")
    monkeypatch.setattr("plant_copilot.agent.get_client", lambda: pytest.fail("the model must not be called"))
    a = docs_rag.answer("מה מגבלת הרעידות של P-101?", "viewer")
    assert a["found"] and a["grounded"] and a["model"] == "חילוץ" and a["cost_usd"] == 0
    assert a["citations"][0]["doc"] == "DS-HPP-101" and a["citations"][0]["page"] == 3
    assert "[DS-HPP-101 p.3]" in a["answer"] and len(a["citations"]) <= 2
    retrieved = {(x["doc"], x["page"]) for x in docs_rag.search("מה מגבלת הרעידות של P-101?", "viewer")["results"]}
    assert {(c["doc"], c["page"]) for c in a["citations"]} <= retrieved


def test_grounded_claude_answer_is_kept_and_costed(monkeypatch):
    import plant_copilot.agent as ag

    fake = _Fake("התראה ב-4.5 mm/s RMS והפסקה ב-7.1 mm/s RMS [DS-HPP-101 p.3]. מעל התראה בודקים תוך 7 ימים [DS-HPP-101 p.3].")
    monkeypatch.setattr(ag, "get_client", lambda: fake)
    before = len(guard.asks())
    a = docs_rag.answer("מה מגבלת הרעידות של P-101?", "viewer", user="בדיקה")
    assert a["model"] == "claude-haiku-5-5" and a["grounded"] and a["cost_usd"] > 0
    assert [(c["doc"], c["page"]) for c in a["citations"]] == [VIB]
    kw = fake.calls[0]
    assert kw["thinking"] == {"type": "disabled"} and kw["max_tokens"] <= 800
    assert "[DS-HPP-101 p.3]" in kw["messages"][0]["content"]  # the model sees the labelled chunks only
    log = guard.asks()
    assert len(log) == before + 1 and log[-1]["agent"] == "docs_rag"


def test_invented_number_or_citation_falls_back(monkeypatch):
    import plant_copilot.agent as ag

    q = "מה מגבלת הרעידות של P-101?"
    for bad, why in [("הפסקה ב-9.3 mm/s RMS [DS-HPP-101 p.3].", "9.3"),  # a number not in the source
                     ("ההספק ב-150 m3/h הוא 310 kW [DS-HPP-101 p.2].", ""),  # a computed value
                     ("התראה ב-4.5 mm/s RMS [CT-SVC-2026 p.2].", "ציטוט"),  # a page that was not retrieved
                     ("התראה ב-4.5 mm/s RMS.", "בלי ציטוט")]:  # no citation at all
        monkeypatch.setattr(ag, "get_client", lambda t=bad: _Fake(t))
        a = docs_rag.answer(q, "viewer")
        assert a["model"] == "חילוץ" and a["grounded"], bad
        assert why in a["note"] and "[DS-HPP-101 p.3]" in a["answer"]


def test_verify_tolerates_rounding_only():
    res = docs_rag.search("NPSH required at rated flow", "viewer", per_page=False)["results"]
    assert docs_rag.verify("NPSHr הוא 7.2 m [DS-HPP-101 p.2]", res)["ok"]
    assert docs_rag.verify("נצילות כ-82 אחוז [DS-HPP-101 p.2]", res)["ok"]       # 82.5 rounded
    assert not docs_rag.verify("NPSHr הוא 7.5 m [DS-HPP-101 p.2]", res)["ok"]   # not a rounding of anything


def test_kill_switch_stops_the_model(monkeypatch):
    monkeypatch.setattr(guard, "killed", lambda: True)
    monkeypatch.setattr("plant_copilot.agent.get_client", lambda: pytest.fail("killed: no model call"))
    a = docs_rag.answer("vibration limit P-101", "viewer")
    assert a["model"] == "חילוץ" and "מושבת" in a["note"]


def test_index_follows_the_files(tmp_path, monkeypatch):
    src = docs_rag.docs_dir()
    for f in src.iterdir():
        if f.suffix in (".pdf", ".json"):
            shutil.copy(f, tmp_path / f.name)
    monkeypatch.setenv("PLANT_DOCS_DIR", str(tmp_path))
    assert "SPEC-MEM-SW440" in {d["id"] for d in docs_rag.catalog("viewer")}
    cat = json.loads((tmp_path / "catalog.json").read_text(encoding="utf-8"))
    cat["documents"] = [d for d in cat["documents"] if d["id"] != "SPEC-MEM-SW440"]
    (tmp_path / "catalog.json").write_text(json.dumps(cat, ensure_ascii=False), encoding="utf-8")
    assert "SPEC-MEM-SW440" not in {d["id"] for d in docs_rag.catalog("viewer")}


def test_search_documents_tool_for_the_assistant():
    t = tools.BY_NAME["search_documents"]
    assert t.read_only and t.level == "internal" and t.schema["required"] == ["query"]
    assert all("search_documents" not in s for s in guard.AGENT_SCOPES.values())
    hit = t.fn(None, query="vibration limit P-101")
    assert hit["found"] and hit["chunks"][0]["cite"] == "[DS-HPP-101 p.3]"
    secret = t.fn(None, query="זמן תגובה של הספק לתקלה קריטית")  # the server level is internal
    assert all("CT-SVC" not in c["cite"] for c in secret.get("chunks", []))
    with pytest.raises(ValueError):
        tools.validate(t, {"query": "x", "evil": 1})


def test_api_roles_and_audit(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from plant_copilot import auth, rag_api

    monkeypatch.setenv("PLANT_AGENT_LLM", "0")
    app = FastAPI()
    app.include_router(rag_api.router)
    c = TestClient(app)
    hdr = lambda u, pin: {"Authorization": "Bearer " + auth.login(u, pin)["token"]}  # noqa: E731
    viewer, engineer = hdr("noa", "4444"), hdr("eiliya", "2222")

    docs = lambda h: {d["id"] for d in c.get("/api/docs", headers=h).json()["documents"]}  # noqa: E731
    assert "CT-SVC-2026" not in docs(viewer) and "CT-SVC-2026" in docs(engineer)

    s = c.get("/api/docs/search", params={"q": "vibration limit P-101"}, headers=viewer).json()
    assert s["found"] and (s["results"][0]["doc"], s["results"][0]["page"]) == VIB and "text" not in s["results"][0]
    assert c.get("/api/docs/search", params={"q": "x"}, headers=viewer).status_code == 400

    a = c.post("/api/docs/ask", json={"question": "מגבלת רעידות למשאבה"}, headers=viewer).json()
    assert a["found"] and a["citations"][0]["doc"] == "DS-HPP-101"
    assert c.post("/api/docs/ask", json={"question": "qwerty zxcvb"}, headers=viewer).json()["found"] is False

    p = c.get("/api/docs/DS-HPP-101/page/3", headers=viewer).json()
    assert p["page"] == 3 and p["pages"] == 4 and "7.1" in p["text"]
    img = c.get("/api/docs/DS-HPP-101/page/3.png", headers=viewer)
    assert img.status_code == 200 and img.headers["content-type"] == "image/png" and img.content[:4] == b"\x89PNG"
    assert c.get("/api/docs/CT-SVC-2026/page/1", headers=viewer).status_code == 403
    assert c.get("/api/docs/CT-SVC-2026/page/1.png", headers=viewer).status_code == 403
    assert c.get("/api/docs/CT-SVC-2026/page/1.png", headers=engineer).status_code == 200
    assert c.get("/api/docs/NOPE/page/1", headers=engineer).status_code == 404

    log = governance.tail(50)
    kinds = {r["tool"] for r in log if r["caller"].startswith("rag:")}
    assert {"docs_search", "docs_ask", "docs_page"} <= kinds
    assert governance.verify_chain()["ok"]
