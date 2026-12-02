"""Regression tests for the security review of 2.12.2026. Each test names the finding it closes."""

from __future__ import annotations

from datetime import datetime

import pytest

from plant_copilot import approvals, config, workorders
from plant_copilot.simulator import build_history

END = datetime(2026, 11, 30, 12)
PINS = {"yossi": "3333", "eiliya": "2222", "dana": "1111", "noa": "4444"}


@pytest.fixture(scope="module", autouse=True)
def data_dir(tmp_path_factory):
    old = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("security")
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = d, d / "historian.db", d / "audit.jsonl"
    sim = build_history(path=config.DB_PATH, offline=True, end=END, seed=7)
    sim.con.close()
    yield d
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = old


@pytest.fixture(scope="module")
def client(data_dir):
    from fastapi.testclient import TestClient
    from plant_copilot import web

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PLANT_TICKER", "0")
        mp.setenv("PLANT_OPCUA", "0")
        mp.setenv("PLANT_DEMO_CONTROLS", "1")
        mp.setattr(web, "build_history",
                   lambda offline=False: build_history(path=data_dir / "web_security.db", offline=True, end=END))
        with TestClient(web.app) as c:
            yield c
        web.STATE["sim"].con.close()


@pytest.fixture(scope="module")
def auth(client):
    cache: dict = {}

    def h(user: str) -> dict:
        if user not in cache:
            r = client.post("/api/login", json={"user": user, "pin": PINS[user]})
            assert r.status_code == 200, r.text
            cache[user] = {"Authorization": "Bearer " + r.json()["token"]}
        return cache[user]
    return h


# ---------- M1: separation of duties through the assistant ----------
def test_an_order_the_assistant_opened_at_my_request_is_not_mine_to_approve(tmp_path):
    """The proposer was stored as "AI לבקשת <name>", which is not equal to "<name>", so the person
    who asked could approve their own order."""
    assert approvals.same_person("AI לבקשת יוסי כהן", "יוסי כהן")
    assert approvals.same_person("יוסי כהן", "יוסי כהן")
    assert not approvals.same_person("AI לבקשת יוסי כהן", "איליה נודלמן")
    assert not approvals.same_person("סוכן הזמנות עבודה", "יוסי כהן")
    p = tmp_path / "wo.db"
    o = workorders.propose("A", "inspection", "בדיקת משאבה", "ראיה", proposed_by="AI לבקשת יוסי כהן", path=p)
    with pytest.raises(PermissionError):
        workorders.decide(o["id"], True, "יוסי כהן", path=p)
    with pytest.raises(PermissionError):
        workorders.return_for_review(o["id"], "יוסי כהן", path=p)
    assert workorders.decide(o["id"], True, "איליה נודלמן", path=p)["status"] == "APPROVED"


# ---------- M2: a route that skipped the approvals center ----------
def test_direct_supplier_approval_route_is_gone(client, auth):
    r = client.post("/api/procurement/approve", json={"rfq": "RFQ-2026-031", "supplier": "x"}, headers=auth("yossi"))
    assert r.status_code in (404, 405)


# ---------- L1: malformed input must be a 4xx, never a 500 ----------
def test_malformed_ids_and_tokens_do_not_crash(client, auth):
    assert client.post("/api/approvals/wo-abc/decide", json={"verdict": "approve"}, headers=auth("yossi")).status_code == 404
    assert client.post("/api/approvals/ap-xyz/decide", json={"verdict": "approve"}, headers=auth("yossi")).status_code == 404
    assert client.get("/api/status", headers={"Authorization": b"Bearer a.\xe9"}).status_code == 401


# ---------- L6: a signed-out token must stay signed out after a restart ----------
def test_signed_out_token_survives_a_restart(client):
    from plant_copilot import auth

    tok = client.post("/api/login", json={"user": "noa", "pin": PINS["noa"]}).json()["token"]
    h = {"Authorization": "Bearer " + tok}
    assert client.get("/api/me", headers=h).status_code == 200
    client.post("/api/logout", headers=h)
    assert client.get("/api/status", headers=h).status_code == 401
    auth._revoked, auth._revoked_loaded_from = {}, None  # what a restart does to the in-memory state
    assert client.get("/api/status", headers=h).status_code == 401


# ---------- M3: forgeries that passed audit verification without the key ----------
def _log(tmp_path, n=5):
    from plant_copilot import governance

    p = tmp_path / "a.jsonl"
    for i in range(n):
        governance.audit("t", {"i": i, "by": "dana"}, {"x": i}, "test", 1, path=p)
    assert governance.verify_chain(p)["ok"]
    return p


def _rehash_without_key(lines):
    """What someone with write access but no key can do: fix every hash and link, drop the signatures."""
    import json

    from plant_copilot import governance

    out, prev = [], "genesis"
    for ln in lines:
        r = json.loads(ln)
        r.pop("sig", None)
        r["prev"] = prev
        r["hash"] = governance._hash(r)
        prev = r["hash"]
        out.append(json.dumps(r, ensure_ascii=False))
    return out


def test_dropping_a_record_and_rehashing_without_the_key_is_detected(tmp_path):
    from plant_copilot import governance

    p = _log(tmp_path)
    lines = p.read_text(encoding="utf-8").splitlines()
    forged = _rehash_without_key(lines[:2] + [lines[3].replace("dana", "yossi")] + lines[4:])
    p.write_text("\n".join(forged) + "\n", encoding="utf-8")
    governance._VERIFIED.clear()
    assert not governance.verify_chain(p)["ok"]


def test_replacing_a_signed_record_with_a_hashless_line_is_detected(tmp_path):
    import json

    from plant_copilot import governance

    p = _log(tmp_path)
    lines = p.read_text(encoding="utf-8").splitlines()
    lines[2] = json.dumps({"ts": "2026-12-01T10:00", "tool": "approve", "args": {"by": "nobody"}})
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    governance._VERIFIED.clear()
    v = governance.verify_chain(p)
    assert not v["ok"] and v["broken_at_line"] == 3


def test_cutting_off_the_end_of_the_log_is_detected(tmp_path):
    from plant_copilot import governance

    p = _log(tmp_path)
    lines = p.read_text(encoding="utf-8").splitlines()
    p.write_text("\n".join(lines[:3]) + "\n", encoding="utf-8")
    governance._VERIFIED.clear()
    v = governance.verify_chain(p)
    assert not v["ok"] and "head" in v["reason"]
    # a forged head does not help without the key
    import json
    last = json.loads(lines[2])["hash"]
    governance._head_path(p).write_text(json.dumps({"hash": last, "sig": "0" * 64}), encoding="utf-8")
    assert not governance.verify_chain(p)["ok"]


def test_the_chain_still_verifies_after_new_records(tmp_path):
    from plant_copilot import governance

    p = _log(tmp_path)
    governance.audit("t", {"i": 99}, None, "test", 1, path=p)
    v = governance.verify_chain(p)
    assert v["ok"] and v["records"] == 6 and governance._read_head(p) not in (None, "invalid")


# ---------- M5: a CSV must not be able to stall the server ----------
def test_csv_with_thousands_of_columns_or_a_huge_line_is_refused():
    from plant_copilot import byod

    wide = (",".join(f"c{i}" for i in range(5000)) + "\n" + ",".join("1" for _ in range(5000)) + "\n") * 3
    with pytest.raises(ValueError):
        byod.Table(wide.encode())
    long_line = "ts,a\n2026-01-01 00:00," + "9" * 200_000 + "\n"
    with pytest.raises(ValueError):
        byod.Table(long_line.encode())


def test_long_format_with_tens_of_thousands_of_tags_is_refused_quickly():
    import time

    from plant_copilot import byod

    # the guard on the number of tags looks at the first rows only, so the flood comes after them
    rows = (["tag,timestamp,value"] + [f"T{i % 10},2026-01-01 00:00,{i}" for i in range(2_500)]
            + [f"X{i},2026-01-01 00:00,{i}" for i in range(40_000)])
    t0 = time.perf_counter()
    with pytest.raises(ValueError):
        byod.Table("\n".join(rows).encode())
    assert time.perf_counter() - t0 < 5


# ---------- H1: the published demo codes must never be reachable from the network ----------
def test_server_refuses_to_listen_beyond_localhost_with_demo_codes(monkeypatch):
    from plant_copilot import auth

    for k in ("PLANT_TRUSTED_PROXY_SECRET", "PLANT_SSO_ONLY", "PLANT_ALLOW_DEMO_USERS"):
        monkeypatch.delenv(k, raising=False)
    assert auth.demo_users_in_use()
    assert auth.exposed_with_demo_codes("127.0.0.1") is None
    assert "demo users" in auth.exposed_with_demo_codes("0.0.0.0")
    monkeypatch.setenv("PLANT_TRUSTED_PROXY_SECRET", "s3cret-for-tests-only-0123456789")
    monkeypatch.setenv("PLANT_SSO_ONLY", "1")
    assert auth.exposed_with_demo_codes("0.0.0.0") is None


# ---------- M4: the demo reset empties the approvals center, so it needs an engineer ----------
def test_demo_reset_needs_an_engineer_and_keeps_a_copy(client, auth):
    import json
    from pathlib import Path

    assert client.post("/api/demo/reset", headers=auth("dana")).status_code == 403
    client.post("/api/automations/propose", json={"step": 8}, headers=auth("dana"))
    r = client.post("/api/demo/reset", headers=auth("yossi"))
    assert r.status_code == 200 and r.json()["approvals_removed"] >= 1
    kept = json.loads((Path(r.json()["kept_in"]) / "approvals.json").read_text(encoding="utf-8"))
    assert kept["approvals"] and kept["approvals"][0]["kind"] == "automation"


# ---------- M6: one client cannot lock every account or grind through codes ----------
def test_login_is_throttled_per_client_before_the_code_is_checked(client):
    from plant_copilot import auth

    auth._client_fails.clear()
    codes = [client.post("/api/login", json={"user": f"nobody{i}", "pin": "0000"}).status_code for i in range(16)]
    assert codes[:12] == [401] * 12 and set(codes[12:]) == {429}
    # the right code does not get through either while the address is blocked, and no real user was locked
    assert client.post("/api/login", json={"user": "noa", "pin": PINS["noa"]}).status_code == 429
    assert auth.locked("noa") == 0 and len(auth._fails) <= 2
    auth._client_fails.clear()
    assert client.post("/api/login", json={"user": "noa", "pin": PINS["noa"]}).status_code == 200


# ---------- L4, L8, L9: upload gate before the body, host header, API pages ----------
def test_uploads_are_refused_before_the_body_is_read(client, auth):
    big = b"x" * 1024
    r = client.post("/api/byod/upload", content=big, headers=auth("noa") | {"Content-Type": "multipart/form-data; boundary=x"})
    assert r.status_code == 403  # a viewer: refused by role, not by a validation error after parsing
    r = client.post("/api/byod/upload", headers=auth("yossi") | {"Content-Type": "multipart/form-data; boundary=x", "Content-Length": str(50 * 1024 * 1024)}, content=b"")
    assert r.status_code in (400, 413)
    r = client.post("/api/decisions/choose", content=b"{" + b" " * 300_000 + b"}", headers=auth("dana") | {"Content-Type": "application/json"})
    assert r.status_code == 413


def test_unknown_host_header_and_api_pages_are_refused(client):
    assert client.get("/healthz", headers={"Host": "attacker.example"}).status_code == 400
    assert client.get("/healthz").status_code == 200
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404


# ---------- L7: the assistant's document search must not out-read the person who asked ----------
def test_assistant_document_search_is_capped_by_the_askers_role(monkeypatch):
    from plant_copilot import config, docs_rag

    seen = {}
    monkeypatch.setattr(docs_rag, "search", lambda q, role, tag=None, k=5: seen.update(role=role) or {"found": False})
    monkeypatch.setattr(config, "MAX_LEVEL", "confidential")
    docs_rag.CALLER_ROLE.set("viewer")
    docs_rag.tool_search("נוהל")
    assert seen["role"] == "viewer"
    docs_rag.CALLER_ROLE.set(None)
    docs_rag.tool_search("נוהל")
    assert seen["role"] == "engineer"  # the MCP server and the agents: the server's level, as before


# ---------- an approved automation is not a label: it runs ----------
def test_approved_wait_automation_escalates_requests_that_wait_too_long(client, auth, data_dir):
    from datetime import datetime, timedelta

    from plant_copilot import agents, automations

    client.post("/api/demo/reset", headers=auth("yossi"))
    # before any approval: proposing changes nothing by itself
    r = client.post("/api/automations/propose", json={"step": 8}, headers=auth("dana")).json()
    assert r["status"] == "PENDING" and r["evidence"] and r["step"] == 8
    a = client.get("/api/automations", headers=auth("dana")).json()
    assert a["pilots"] == [] and a["process"]["bottleneck"]["proposal"]["status"] == "PENDING"
    t0 = datetime(2026, 11, 30, 12)
    for h in range(6):
        agents._escalations((t0 + timedelta(hours=h)).isoformat(timespec="minutes"))
    assert automations.state()["log"] == []
    # an engineer who did not propose approves: the pilot is active
    assert client.post(f"/api/approvals/{r['id']}/decide", json={"verdict": "approve"}, headers=auth("yossi")).status_code == 200
    p = client.get("/api/automations", headers=auth("dana")).json()["pilots"]
    assert len(p) == 1 and p[0]["runs"] and p[0]["step"] == 8 and p[0]["after_hours"] == 4
    # a new request now waits: after 4 simulated hours it is escalated, once
    other = client.post("/api/automations/propose", json={"step": 2}, headers=auth("dana")).json()
    for h in range(6, 13):
        agents._escalations((t0 + timedelta(hours=h)).isoformat(timespec="minutes"))
    log = automations.state()["log"]
    assert [x["item"] for x in log] == [other["id"]]
    pend = client.get("/api/approvals", headers=auth("yossi")).json()["pending"]
    assert next(x for x in pend if x["id"] == other["id"])["escalated"]
    assert any(e["agent"] == "escalation" for e in agents.feed(10))
    # once it is decided it is no longer watched
    client.post(f"/api/approvals/{other['id']}/decide", json={"verdict": "reject"}, headers=auth("yossi"))
    agents._escalations((t0 + timedelta(hours=14)).isoformat(timespec="minutes"))
    assert other["id"] not in automations.state()["watch"]
    client.post("/api/demo/reset", headers=auth("yossi"))
    assert automations.state()["log"] == []
