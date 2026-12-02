"""Pilot deployment features: SSO through a reverse proxy, health endpoints, security headers,
audit copy to a SIEM over syslog, retention of the model-call log. All of them are off by
default; the first test of each group checks that the demo behaves exactly as before."""

from __future__ import annotations

import json
import socket
import time
from datetime import datetime, timedelta

import pytest

from plant_copilot import config, governance, guard, siem, sso
from plant_copilot.simulator import build_history

END = datetime(2026, 11, 30, 12)
SECRET = "s3cret-for-tests-only-0123456789"
MAPPING = "plant-viewers=viewer;plant-operators=operator;plant-engineers=engineer"
SSO_ENV = ("PLANT_TRUSTED_PROXY_SECRET", "PLANT_SSO_GROUP_ROLES", "PLANT_SSO_ONLY", "PLANT_AUDIT_SYSLOG",
           "PLANT_SSO_USER_HEADER", "PLANT_SSO_NAME_HEADER", "PLANT_SSO_GROUPS_HEADER", "PLANT_SSO_SECRET_HEADER")


@pytest.fixture(scope="module", autouse=True)
def data_dir(tmp_path_factory):
    """Own temp data dir for the whole module; the previous paths are put back afterwards."""
    old = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("deploy")
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = d, d / "historian.db", d / "audit.jsonl"
    sim = build_history(path=config.DB_PATH, offline=True, end=END, seed=7)
    sim.con.close()
    yield d
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = old


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for k in SSO_ENV:
        monkeypatch.delenv(k, raising=False)
    sso.reset_seen()


@pytest.fixture(scope="module")
def client(data_dir):
    """One app for the module (the simulator keeps its database open). The SSO and syslog settings
    are read on each request, so every test sets its own with monkeypatch."""
    from fastapi.testclient import TestClient
    from plant_copilot import web

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PLANT_TICKER", "0")
        mp.setenv("PLANT_OPCUA", "0")
        mp.setattr(web, "build_history",
                   lambda offline=False: build_history(path=data_dir / "web_deploy.db", offline=True, end=END))
        with TestClient(web.app) as c:
            yield c
        web.STATE["sim"].con.close()


def proxy(user="alice", groups="plant-engineers", secret=SECRET, name="Alice Cohen"):
    h = {"X-Forwarded-User": user, "X-Forwarded-Groups": groups, "X-Forwarded-Preferred-Username": name}
    if secret is not None:
        h["X-Plant-Proxy-Secret"] = secret
    return h


def sso_on(monkeypatch, only=False):
    monkeypatch.setenv("PLANT_TRUSTED_PROXY_SECRET", SECRET)
    monkeypatch.setenv("PLANT_SSO_GROUP_ROLES", MAPPING)
    if only:
        monkeypatch.setenv("PLANT_SSO_ONLY", "1")


def logins(n=400):
    return [r for r in governance.tail(n) if r.get("tool") == "login"]


# ---------------- SSO ----------------
def test_sso_off_by_default_ignores_the_headers_completely(client):
    """Without PLANT_TRUSTED_PROXY_SECRET, identity headers (even with a 'secret') change nothing."""
    before = len(logins())
    assert c_status(client, proxy()) == 401
    assert client.get("/api/me", headers=proxy()).status_code == 401
    assert client.get("/api/audit", headers=proxy()).status_code == 401
    assert len(logins()) == before                       # nothing was audited as an SSO sign-in
    assert sso.identify(proxy()) == (None, None)
    # the local code login works exactly as before
    tok = client.post("/api/login", json={"user": "dana", "pin": "1111"}).json()["token"]
    assert client.get("/api/status", headers={"Authorization": "Bearer " + tok}).status_code == 200


def c_status(client, headers):
    return client.get("/api/status", headers=headers).status_code


def test_sso_accepted_maps_role_and_is_audited_once(client, monkeypatch):
    sso_on(monkeypatch)
    me = client.get("/api/me", headers=proxy()).json()
    assert me == {"id": "sso:alice", "name": "Alice Cohen", "role": "engineer"}
    assert c_status(client, proxy()) == 200
    assert client.get("/api/audit", headers=proxy()).status_code == 200    # operator and up
    sso_ok = [r for r in logins() if r["args"].get("via") == "sso" and r["args"]["user"] == "sso:alice"]
    assert len(sso_ok) == 1 and sso_ok[0]["args"]["user"] == "sso:alice" and sso_ok[0]["args"]["role"] == "engineer"
    assert governance.verify_chain()["ok"]


def test_sso_wrong_secret_is_rejected_and_audited(client, monkeypatch):
    sso_on(monkeypatch)
    h = proxy(user="mallory", secret="x" * len(SECRET))
    assert c_status(client, h) == 401
    assert client.get("/api/me", headers=h).status_code == 401
    rec = [r for r in logins() if r["args"].get("user") == "mallory"]
    assert rec and rec[0]["args"]["ok"] is False and rec[0]["args"]["reason"] == "bad_proxy_secret"
    # a valid local token does not rescue a request that carries forged proxy headers
    tok = client.post("/api/login", json={"user": "dana", "pin": "1111"}).json()["token"]
    assert c_status(client, h | {"Authorization": "Bearer " + tok}) == 401


def test_sso_missing_secret_is_rejected(client, monkeypatch):
    sso_on(monkeypatch)
    h = proxy(user="eve", secret=None)
    assert c_status(client, h) == 401
    rec = [r for r in logins() if r["args"].get("user") == "eve"]
    assert rec and rec[0]["args"]["reason"] == "missing_proxy_secret"


def test_sso_weak_secret_fails_closed(client, monkeypatch):
    monkeypatch.setenv("PLANT_TRUSTED_PROXY_SECRET", "short")
    monkeypatch.setenv("PLANT_SSO_GROUP_ROLES", MAPPING)
    assert c_status(client, proxy(secret="short")) == 401
    assert sso.config_status()["ok"] is False


def test_sso_group_mapping(client, monkeypatch):
    sso_on(monkeypatch)
    # highest mapped role wins; unmapped groups are ignored
    op = proxy(user="bob", groups="everyone, plant-viewers ,plant-operators")
    assert client.get("/api/me", headers=op).json()["role"] == "operator"
    assert client.get("/api/audit", headers=op).status_code == 200
    assert client.post("/api/pause?paused=true", headers=op).status_code == 403    # engineer only
    viewer = proxy(user="vic", groups="plant-viewers")
    assert c_status(client, viewer) == 200
    assert client.post("/api/workorders", json={"train": "A", "kind": "other", "title": "t", "details": "d"},
                       headers=viewer).status_code == 403
    # a person whose groups map to nothing gets no access at all
    stranger = proxy(user="sam", groups="finance,hr")
    r = client.get("/api/status", headers=stranger)
    assert r.status_code == 403
    assert [x for x in logins() if x["args"].get("user") == "sam"][0]["args"]["reason"] == "unmapped_group"
    assert c_status(client, proxy(user="nog", groups="")) == 403


def test_group_mapping_parser():
    assert sso.group_roles("a=viewer;b=operator;c=engineer") == {"a": "viewer", "b": "operator", "c": "engineer"}
    assert sso.group_roles("a=viewer,b=engineer") == {"a": "viewer", "b": "engineer"}
    # an LDAP DN keeps its commas and "=" when pairs are separated by ";"
    assert sso.group_roles("cn=eng,ou=groups=engineer;x=root") == {"cn=eng,ou=groups": "engineer"}
    assert sso.group_roles("") == {}
    assert sso.role_for(["a", "c"], {"a": "viewer", "c": "engineer"}) == "engineer"
    assert sso.role_for(["z"], {"a": "viewer"}) is None


def test_sso_only_turns_off_the_local_login(client, monkeypatch):
    tok = client.post("/api/login", json={"user": "dana", "pin": "1111"}).json()["token"]  # issued before
    sso_on(monkeypatch, only=False)
    assert client.post("/api/login", json={"user": "dana", "pin": "1111"}).status_code == 200  # still on
    sso_on(monkeypatch, only=True)
    r = client.post("/api/login", json={"user": "dana", "pin": "1111"})
    assert r.status_code == 403
    assert client.get("/api/users").json() == []
    assert c_status(client, {"Authorization": "Bearer " + tok}) == 401     # old local tokens stop working
    assert c_status(client, proxy()) == 200                                 # the proxy identity works
    assert any(x["args"].get("disabled") for x in logins())


def test_sso_header_names_are_configurable(client, monkeypatch):
    sso_on(monkeypatch)
    monkeypatch.setenv("PLANT_SSO_USER_HEADER", "X-Auth-Request-User")
    monkeypatch.setenv("PLANT_SSO_GROUPS_HEADER", "X-Auth-Request-Groups")
    h = {"X-Auth-Request-User": "dan", "X-Auth-Request-Groups": "plant-operators", "X-Plant-Proxy-Secret": SECRET}
    assert client.get("/api/me", headers=h).json()["id"] == "sso:dan"


# ---------------- health ----------------
def test_health_endpoints_need_no_login_and_reveal_nothing(client, data_dir):
    h = client.get("/healthz")
    assert h.status_code == 200 and h.json() == {"status": "ok"}
    r = client.get("/readyz")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {"status": "ready", "checks": {"historian": True, "audit_chain": True, "data_dir": True}}
    assert str(data_dir) not in r.text and "\\" not in r.text
    assert not list(data_dir.glob(".ready-*"))                     # the write probe cleans up after itself


def test_readyz_fails_when_the_historian_is_missing(client, monkeypatch):
    from plant_copilot import historian

    def gone(path=None):
        raise FileNotFoundError("historian not found: C:/secret/path")

    monkeypatch.setattr(historian, "open_ro", gone)
    from plant_copilot import health
    monkeypatch.setitem(health._READY, "value", None)  # readiness is cached for a few seconds
    r = client.get("/readyz")
    monkeypatch.setitem(health._READY, "value", None)  # and the failed answer must not be served to the next test
    assert r.status_code == 503 and r.json()["checks"]["historian"] is False
    assert "secret" not in r.text


# ---------------- security headers ----------------
def test_security_headers_on_every_response(client):
    for path in ("/healthz", "/api/status", "/"):                  # including the 401 from the sign-in gate
        r = client.get(path)
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["x-frame-options"] == "DENY"
        assert r.headers["referrer-policy"] == "same-origin"
        assert "camera=()" in r.headers["permissions-policy"]
        assert "strict-transport-security" not in r.headers       # plain HTTP: no HSTS
        assert "content-security-policy" not in r.headers         # no enforcing CSP (Google Fonts, CDN, inline handlers)
    r = client.get("/healthz", headers={"X-Forwarded-Proto": "https"})
    assert r.headers["strict-transport-security"].startswith("max-age=")


# ---------------- SIEM over syslog ----------------
def test_siem_off_by_default():
    assert siem.status() == {"enabled": False}
    assert siem.target() == ""


def test_audit_record_is_copied_to_syslog_udp(tmp_path, monkeypatch):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind(("127.0.0.1", 0))
    rx.settimeout(5)
    monkeypatch.setenv("PLANT_AUDIT_SYSLOG", f"127.0.0.1:{rx.getsockname()[1]}")
    p = tmp_path / "a.jsonl"
    try:
        rec = governance.audit("login", {"user": "שרה", "ok": True}, None, "auth", 0, path=p)
        data, _ = rx.recvfrom(65535)
    finally:
        rx.close()
    msg = data.decode("utf-8")
    assert msg.startswith(f"<{siem.PRI}>1 ") and " plant-copilot " in msg and " audit - " in msg
    sent = json.loads(msg[msg.index("{"):])
    assert sent == json.loads(json.dumps(rec, ensure_ascii=False, default=str))   # same hash and signature
    assert json.loads(p.read_text(encoding="utf-8").splitlines()[0]) == sent      # local record unchanged
    assert governance.verify_chain(p)["ok"]
    assert siem.flush(2) and siem.status()["sent"] >= 1


def test_collector_down_never_blocks_or_breaks_the_chain(tmp_path, monkeypatch):
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()                                              # nothing listens on this port now
    monkeypatch.setenv("PLANT_AUDIT_SYSLOG", f"tcp://127.0.0.1:{port}")
    p = tmp_path / "b.jsonl"
    t0 = time.perf_counter()
    for i in range(20):
        governance.audit("t", {"i": i}, None, "test", 0, path=p)
    assert time.perf_counter() - t0 < 2.0                  # the request path never waits for the collector
    assert governance.verify_chain(p) == {"ok": True, "records": 20, "legacy": 0}
    siem.flush(10)
    st = siem.status()
    assert st["enabled"] and st["proto"] == "tcp" and st["failed"] >= 1 and st["sent"] == 0
    monkeypatch.setenv("PLANT_AUDIT_SYSLOG", "not a target")
    governance.audit("t", {"i": 99}, None, "test", 0, path=p)    # a bad setting never fails the request
    assert siem.status() == {"enabled": True, "valid": False}


def test_syslog_target_parser():
    assert siem.parse_target("10.0.0.5:514") == ("udp", "10.0.0.5", 514)
    assert siem.parse_target("tcp://siem.local:6514") == ("tcp", "siem.local", 6514)
    assert siem.parse_target("udp://[::1]:514") == ("udp", "::1", 514)
    for bad in ("siem.local", "http://x:1", "x:0", "x:port"):
        with pytest.raises(ValueError):
            siem.parse_target(bad)


# ---------------- retention ----------------
def test_retention_archives_old_model_calls_and_never_touches_the_audit_log(tmp_path, monkeypatch, capsys):
    from plant_copilot import retention

    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    monkeypatch.setattr(config, "AUDIT_PATH", tmp_path / "data" / "audit.jsonl")
    (tmp_path / "data").mkdir()
    now = datetime.now()
    old = [{"ts": (now - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S"), "cost_usd": 0.01, "q": d} for d in (90, 45, 31)]
    new = [{"ts": (now - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S"), "cost_usd": 0.01, "q": d} for d in (29, 1, 0)]
    for r in old + new:
        guard.log_ask(r)
    with guard.ASK_LOG().open("a", encoding="utf-8") as f:
        f.write("{torn line\n")
    for i in range(3):
        governance.audit("t", {"i": i}, None, "test", 0)
    audit_before = config.AUDIT_PATH.read_text(encoding="utf-8")
    log_before = guard.ASK_LOG().read_text(encoding="utf-8")
    backups = tmp_path / "backups"

    # dry run: reports, changes nothing, writes nothing
    assert retention.main(["--days", "30", "--dry-run", "--backup-dir", str(backups)]) == 0
    out = capsys.readouterr().out
    assert "would archive 3" in out and "never pruned" in out
    assert guard.ASK_LOG().read_text(encoding="utf-8") == log_before and not backups.exists()
    assert config.AUDIT_PATH.read_text(encoding="utf-8") == audit_before

    # real run: old records move to the archive, the rest and the unreadable line stay
    assert retention.main(["--days", "30", "--backup-dir", str(backups)]) == 0
    out = capsys.readouterr().out
    assert "archived 3" in out and "never pruned" in out
    arcs = list(backups.glob("ask_log_before_*.jsonl"))
    assert len(arcs) == 1
    assert sorted(json.loads(x)["q"] for x in arcs[0].read_text(encoding="utf-8").splitlines()) == [31, 45, 90]
    kept = guard.ASK_LOG().read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["q"] for x in kept[:3]] == [29, 1, 0] and kept[3] == "{torn line"
    assert [r["q"] for r in guard.asks()] == [29, 1, 0]
    # the signed audit log: every old record still there, one "retention" record added, chain intact
    after = config.AUDIT_PATH.read_text(encoding="utf-8")
    assert after.startswith(audit_before)
    added = [json.loads(x) for x in after[len(audit_before):].splitlines()]
    assert [r["tool"] for r in added] == ["retention"] and added[0]["args"]["archived"] == 3
    assert governance.verify_chain()["ok"]

    # nothing old left: a second run archives nothing and writes no new file
    assert retention.main(["--days", "30", "--backup-dir", str(backups)]) == 0
    assert len(list(backups.glob("*.jsonl"))) == 1
    assert retention.main(["--days", "0"]) == 2


# ---------------- the app's own honesty lists ----------------
def test_datasec_reflects_what_exists(client, monkeypatch):
    tok = client.post("/api/login", json={"user": "dana", "pin": "1111"}).json()["token"]
    h = {"Authorization": "Bearer " + tok}
    ds = client.get("/api/datasec", headers=h).json()
    assert set(ds) == {"sources", "checks", "gaps"}
    checks = {c["name"]: c for c in ds["checks"]}
    assert checks["תצורת הכניסה תקינה"]["ok"] and "כבוי" in checks["תצורת הכניסה תקינה"]["detail"]
    assert checks["בדיקת מוכנות (readyz)"]["ok"]
    assert not any("SIEM" in n for n in checks)                       # no collector configured, no check row
    assert any("לא נבדק מול ספק זהות אמיתי" in g and "כבוי" in g for g in ds["gaps"])
    assert any("לא נבנה ולא הורץ" in g for g in ds["gaps"])

    sso_on(monkeypatch)
    monkeypatch.setenv("PLANT_AUDIT_SYSLOG", "127.0.0.1:9")
    ds = client.get("/api/datasec", headers=h).json()
    checks = {c["name"]: c for c in ds["checks"]}
    assert "3 קבוצות" in checks["תצורת הכניסה תקינה"]["detail"]
    assert "העתק היומן ל-SIEM" in checks
    assert any("פעיל" in g for g in ds["gaps"])


def test_a_second_server_on_the_same_data_dir_does_not_hijack_the_historian(tmp_path, monkeypatch):
    """Found on 2.12.2026: every start rewrites data/current_db.txt, and the first server then read
    the second server's history. A process now keeps the historian it built."""
    from plant_copilot import config, historian, simulator

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "historian.db")
    monkeypatch.setattr(historian, "_OWN", None)
    simulator.build_history(days=2, offline=True)
    mine = historian.current_path()
    assert mine.parent == tmp_path and mine.exists()
    other = tmp_path / "historian-other.db"
    other.write_bytes(mine.read_bytes())
    (tmp_path / "current_db.txt").write_text(other.name, encoding="utf-8")  # what a second server does
    assert historian.current_path() == mine
    monkeypatch.setattr(historian, "_OWN", None)  # a separate reader (the MCP server) still follows the pointer
    assert historian.current_path() == other

