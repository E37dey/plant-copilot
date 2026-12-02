"""Adoption and measured value: counting people's acts from known records (audit log, model-call log,
approvals and work-order stores), window edges, empty logs, privacy below engineer, a demo reset, double
counting, before/after on a known step, the 'too soon' path, the CIP effects against the chemicals screen, roles,
and that no route writes anything."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import datetime, timedelta

import pytest

from plant_copilot import adopt, approvals, chem, config, simulator, tariff, workorders
from plant_copilot.historian import open_ro
from plant_copilot.simulator import build_history

END = datetime(2026, 11, 30, 12)
NOW = datetime(2026, 12, 1, 12, 0)
USERS = [{"id": "dana", "name": "דנה לוי", "role": "operator"}, {"id": "eiliya", "name": "איליה נודלמן", "role": "engineer"},
         {"id": "yossi", "name": "יוסי כהן", "role": "engineer"}, {"id": "noa", "name": "נועה ברק", "role": "viewer"}]


@pytest.fixture(scope="module", autouse=True)
def historian(tmp_path_factory):
    saved = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("adopt")
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = d, d / "historian.db", d / "audit.jsonl"
    sim = build_history(path=config.DB_PATH, offline=True, end=END, seed=7)
    yield sim
    sim.con.close()
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = saved


@pytest.fixture
def con():
    c = open_ro()
    yield c
    c.close()


@pytest.fixture
def stores(tmp_path, monkeypatch):
    """A fresh data dir per test for the logs and stores (the historian stays where the module put it)."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "AUDIT_PATH", tmp_path / "audit.jsonl")
    return tmp_path


def _t(dt: datetime) -> str:
    return dt.isoformat(timespec="seconds")


def _audit(path, recs: list[dict]) -> None:
    with path.open("a", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps({"result_chars": 0, "ms": 1, "args": {}} | r, ensure_ascii=False) + "\n")


def _known_records(d) -> None:
    """The records every counting test starts from. Expected, at NOW over 30 days:
    yossi: 2 sign-ins, 1 question (documents), 1 decision; active in 7 days.
    dana: 1 sign-in exactly 7 days back, 1 upload, 1 question (assistant), 2 proposals; active in 7 days.
    eiliya: one sign-in 31 days back only. noa: never signed in."""
    _audit(config.AUDIT_PATH, [
        {"ts": _t(NOW - timedelta(days=1)), "caller": "auth", "tool": "login", "args": {"user": "yossi", "ok": True}},
        {"ts": _t(NOW - timedelta(days=10)), "caller": "auth", "tool": "login", "args": {"user": "yossi", "ok": True}},
        {"ts": _t(NOW - timedelta(days=7)), "caller": "auth", "tool": "login", "args": {"user": "dana", "ok": True}},
        {"ts": _t(NOW - timedelta(hours=1)), "caller": "auth", "tool": "login", "args": {"user": "noa", "ok": False}},
        {"ts": _t(NOW - timedelta(days=31)), "caller": "auth", "tool": "login", "args": {"user": "eiliya", "ok": True}},
        {"ts": _t(NOW - timedelta(days=2)), "caller": "rag:יוסי כהן", "tool": "docs_ask", "args": {"q": "x"}},
        {"ts": _t(NOW - timedelta(days=3)), "caller": "human", "tool": "byod_upload", "args": {"by": "דנה לוי"}},
        # the audit line of a store-backed act, written seconds after its store row: the act is counted once
        {"ts": _t(NOW - timedelta(days=1)), "caller": "human", "tool": "approval_decision", "args": {"by": "יוסי כהן"}},
        {"ts": _t(NOW - timedelta(days=2)), "caller": "human", "tool": "chem_dosing_proposal", "args": {"by": "דנה לוי", "item": "ap-1"}},
        # a second click that found the open request and filed nothing
        {"ts": _t(NOW - timedelta(days=2, minutes=-1)), "caller": "human", "tool": "chem_dosing_proposal",
         "args": {"by": "דנה לוי", "item": "ap-1", "duplicate": True}},
        # software, not people
        {"ts": _t(NOW - timedelta(days=1)), "caller": "assistant:יוסי כהן:engineer", "tool": "plant_status"},
        {"ts": _t(NOW - timedelta(days=1)), "caller": "dashboard", "tool": "plant_status"},
        {"ts": _t(NOW - timedelta(days=1)), "caller": "agent:shift_briefer", "tool": "plant_status"},
        # the presenter's controls: not use
        {"ts": _t(NOW - timedelta(days=1)), "caller": "human", "tool": "advance", "args": {"by": "יוסי כהן"}},
        {"ts": _t(NOW - timedelta(days=1)), "caller": "human", "tool": "demo_reset", "args": {"by": "יוסי כהן"}},
        # after NOW: in no window
        {"ts": _t(NOW + timedelta(hours=1)), "caller": "human", "tool": "decision_choice", "args": {"by": "יוסי כהן"}},
    ])
    with (d / "ask_log.jsonl").open("w", encoding="utf-8") as f:
        f.write(json.dumps({"ts": _t(NOW - timedelta(days=1)), "user": "דנה לוי", "role": "operator", "question": "q"},
                           ensure_ascii=False) + "\n")
        # the documents assistant's own model call for yossi's question: counted from its audit line, not again
        f.write(json.dumps({"ts": _t(NOW - timedelta(days=2)), "agent": "docs_rag", "user": "יוסי כהן", "question": "x"},
                           ensure_ascii=False) + "\n")
    a = approvals.create("dosing", "chem", "דנה לוי", "שינוי מינון", "r", [], "גבוה", [], "a", ref="dosing:sbs")
    approvals.decide(a["id"], "approve", "יוסי כהן")
    wo = workorders.propose("A", "cip", "ניקוי", "d", source="ai", proposed_by="AI לבקשת דנה לוי")
    workorders.propose("B", "pump", "משאבה", "d", source="agent")
    c = sqlite3.connect(d / "approvals.db")
    c.execute("UPDATE approvals SET created=?, decided_at=?",
              (_t(NOW - timedelta(days=2))[:16], _t(NOW - timedelta(days=1))[:16]))
    c.commit()
    c.close()
    c = sqlite3.connect(d / "workorders.db")
    c.execute("UPDATE work_orders SET created=?", (_t(NOW - timedelta(days=4))[:16],))
    c.commit()
    c.close()
    assert wo


def _person(s, uid):
    return next(p for p in s["people"] if p["id"] == uid)


# ---------------------------------------------------------------- counting
def test_counts_from_known_records(stores, monkeypatch):
    monkeypatch.setattr("plant_copilot.auth.list_users", lambda: USERS)
    _known_records(stores)
    s = adopt.adoption(now=NOW)
    assert s["registered"] == 4 and s["active_7"] == 2 and s["active_30"] == 2
    y, d, e = _person(s, "yossi"), _person(s, "dana"), _person(s, "eiliya")
    assert y["counts_30"] == {"sign_in": 2, "question": 1, "proposal": 0, "decision": 1, "upload": 0, "action": 0}
    assert d["counts_30"] == {"sign_in": 1, "question": 1, "proposal": 2, "decision": 0, "upload": 1, "action": 0}
    assert y["active_7"] and d["active_7"] and not e["active_30"] and e["sign_ins_all"] == 1
    assert [p["id"] for p in s["never_signed_in"]] == ["noa"] and s["never_count"] == 1   # a failed sign-in is not one
    sk = s["skipped"]
    assert sk["failed_sign_in"] == 1 and sk["duplicate_request"] == 1 and sk["demo_controls"] == 2
    assert sk["same_act_in_store"] == 2                                  # the dosing proposal and the decision
    assert sk["software"] == 5                                           # 3 software callers, the agent's WO, the docs_rag call
    used = {f["id"]: f for f in s["features_used"]}
    assert used["docs"]["count_30"] == 1 and used["docs"]["questions_30"] == 1
    assert used["assistant"]["users_30"] == 1 and used["assistant"]["count_30"] == 1 and used["approve"]["count_30"] == 1
    assert used["workorder"]["count_30"] == 1 and used["dosing"]["count_30"] == 1 and used["byod"]["count_30"] == 1
    assert "decisions" not in used and "demo" not in used                # after NOW; demo controls are not a feature
    assert {f["id"] for f in s["features_unused"]} >= {"decisions", "setpoint", "finance", "kill"}
    # the trend: one point per day, last day is today; yesterday had yossi and dana
    assert len(s["trend"]) == adopt.TREND_DAYS and s["trend"][-1]["d"] == NOW.date().isoformat()
    yday = next(t for t in s["trend"] if t["d"] == (NOW - timedelta(days=1)).date().isoformat())
    assert yday["active"] == 2 and yday["sign_ins"] == 1 and yday["actions"] == 2
    rules = {(x["rule"], x["user"]) for x in s["next_steps"]}
    assert rules == {("never", "noa"), ("lapsed", "eiliya")}
    sources = {x["id"]: x for x in s["sources"]}
    assert sources["approvals"]["records"] == 1 and sources["workorders"]["records"] == 2 and sources["asks"]["records"] == 2
    assert sources["agents"]["axis"] == "plant" and sources["audit"]["axis"] == "wall" and s["read_errors"] == []


def test_role_filter_narrows_the_list_not_the_totals(stores, monkeypatch):
    monkeypatch.setattr("plant_copilot.auth.list_users", lambda: USERS)
    _known_records(stores)
    s = adopt.adoption(now=NOW, role="engineer")
    assert sorted(p["id"] for p in s["people"]) == ["eiliya", "yossi"]
    assert s["registered"] == 4 and s["active_7"] == 2
    assert ("never", "noa") in {(x["rule"], x["user"]) for x in s["next_steps"]}
    roles = {g["key"]: g for g in s["by_role"]}
    assert roles["engineer"]["users"] == 2 and roles["engineer"]["active_30"] == 1 and roles["viewer"]["never"] == 1


def test_window_edges():
    assert adopt.in_window(NOW - timedelta(days=7), NOW, 7)
    assert not adopt.in_window(NOW - timedelta(days=7, seconds=1), NOW, 7)
    assert adopt.in_window(NOW, NOW, 7) and not adopt.in_window(NOW + timedelta(seconds=1), NOW, 7)
    ev, _ = adopt.events_from([
        {"ts": _t(NOW - timedelta(days=7)), "caller": "auth", "tool": "login", "args": {"user": "dana", "ok": True}},
        {"ts": _t(NOW - timedelta(days=7, minutes=1)), "caller": "auth", "tool": "login", "args": {"user": "yossi", "ok": True}},
        {"ts": _t(NOW - timedelta(days=30)), "caller": "auth", "tool": "login", "args": {"user": "eiliya", "ok": True}},
    ], [], [], [], USERS)
    s = adopt.summarize(ev, USERS, NOW)
    assert s["active_7"] == 1 and s["active_30"] == 3


def test_a_name_that_is_not_a_user_is_not_counted_as_one():
    ev, sk = adopt.events_from([{"ts": _t(NOW), "caller": "human", "tool": "submit_idea", "args": {"by": "מישהו"}},
                                {"ts": "", "caller": "auth", "tool": "login", "args": {"user": "dana", "ok": True}}],
                               [{"ts": _t(NOW), "user": "אורח"}], [], [], USERS)
    assert ev == [] and sk["unknown_person"] == 2 and sk["unreadable"] == 1


def test_model_calls_of_other_assistants_are_not_counted_twice():
    """Shapes of the reviewer's double.py (rag_api.py, docs_rag.py, engbom_vision.py, agents.py): one documents
    question writes an audit line and a model-call line; so does a drawing read. Each act counts once."""
    users = [{"id": "noa", "name": "נועה ברק", "role": "viewer"}, {"id": "yossi", "name": "יוסי כהן", "role": "engineer"}]
    T = "2026-12-01T10:00:00"
    audit = [{"ts": T, "caller": "rag:נועה ברק", "tool": "docs_ask", "args": {"question": "q", "role": "viewer"}},
             {"ts": T, "caller": "human", "tool": "engbom_vision_run", "args": {"by": "יוסי כהן"}}]
    asks = [{"ts": T, "model": "m", "agent": "docs_rag", "role": "viewer", "user": "נועה ברק", "question": "q"},
            {"ts": T, "model": "m", "agent": "engbom_vision", "role": "engineer", "user": "יוסי כהן", "question": "vision:x"},
            {"ts": T, "model": "m", "agent": "shift_briefer"},
            {"ts": T, "model": "m", "role": "engineer", "user": "יוסי כהן", "route": "ask", "question": "q2"}]
    ev, sk = adopt.events_from(audit, asks, [], [], users)
    got = sorted((e["user"], e["type"], e["feature"]) for e in ev)
    assert got == [("noa", "question", "docs"), ("yossi", "action", "quote"), ("yossi", "question", "assistant")]
    assert sk["software"] == 3


def test_demo_controls_are_not_use():
    ev, sk = adopt.events_from([{"ts": _t(NOW), "caller": "human", "tool": t, "args": {"by": "יוסי כהן"}}
                                for t in ("advance", "pause", "demo_reset")], [], [], [], USERS)
    assert ev == [] and sk["demo_controls"] == 3
    assert "demo" not in adopt.FEATURE_HE and not adopt.DEMO_TOOLS & set(adopt.TOOL_FEATURE)


def test_empty_logs_say_so_and_create_nothing(stores):
    s = adopt.adoption(now=NOW)
    assert s["registered"] == 4 and s["active_7"] == 0 and s["events"] == 0 and len(s["never_signed_in"]) == 4
    assert s["features_used"] == [] and all(t["active"] == 0 for t in s["trend"]) and s["span"]["days"] == 0
    assert "לא נכנסו אף פעם" in s["headline"]
    assert not (stores / "approvals.db").exists() and not (stores / "workorders.db").exists()   # reading made no store
    assert not config.AUDIT_PATH.exists()


def test_a_store_that_cannot_be_read_says_so(stores, monkeypatch):
    monkeypatch.setattr("plant_copilot.auth.list_users", lambda: USERS)
    (stores / "approvals.db").write_bytes(b"this is not a database" * 50)
    s = adopt.adoption(now=NOW)
    assert any("מרכז האישורים לא נקרא" in x for x in s["read_errors"])
    src = {x["id"]: x for x in s["sources"]}
    assert src["approvals"]["error"] and src["workorders"]["error"] is None
    appr, errs = adopt.approved_items()
    assert appr == [] and any("מרכז האישורים לא נקרא" in x for x in errs)


def test_the_parsed_log_is_reused_until_the_file_changes(stores):
    p = stores / "x.jsonl"
    p.write_text("a\n", encoding="utf-8")
    calls = []
    load = lambda: calls.append(1) or p.read_text(encoding="utf-8")  # noqa: E731
    assert adopt._cached(p, load) == adopt._cached(p, load) == "a\n" and len(calls) == 1
    p.write_text("a\nbb\n", encoding="utf-8")
    assert adopt._cached(p, load) == "a\nbb\n" and len(calls) == 2


# ---------------------------------------------------------------- privacy
def _pseudo(v: str) -> str:
    return "עובד-" + hashlib.sha256(("plant|" + v).encode("utf-8")).hexdigest()[:5]


def test_below_engineer_the_view_holds_no_other_person(stores, monkeypatch):
    monkeypatch.setattr("plant_copilot.auth.list_users", lambda: USERS)
    _known_records(stores)
    s = adopt.adoption(now=NOW)
    for me in ({"id": "dana", "role": "operator"}, {"id": "noa", "role": "viewer"}):
        v = adopt.view_for(s, me)
        txt = json.dumps(v, ensure_ascii=False)
        for u in USERS:
            if u["id"] == me["id"]:
                continue
            for bad in (f'"{u["id"]}"', u["name"], _pseudo(u["id"]), _pseudo(u["name"])):
                assert bad not in txt, (me["id"], bad)
        assert [p["id"] for p in v["people"]] == [me["id"]] and v["never_signed_in"] == []
        assert all(x["user"] == me["id"] for x in v["next_steps"])
        assert v["by_role"] == [] and v["by_role_hidden"] == 3 and v["by_dept"] == []   # every group is under 3
        assert v["registered"] == 4 and v["never_count"] == 1 and v["active_7"] == 2 and v["features_used"]
        assert not v["can_see_names"] and v["privacy"]["purpose"] == "המדידה היא לתכנון הדרכה, לא להערכת עובדים."
    e = adopt.view_for(s, {"id": "yossi", "role": "engineer"})
    assert e["can_see_names"] and {p["name"] for p in e["people"]} == {u["name"] for u in USERS}
    assert "לא להערכת עובדים" in e["privacy"]["purpose"] and "אין אנונימיות" in e["privacy"]["anonymity"]


def test_a_group_of_three_or_more_is_shown_and_a_smaller_one_is_not():
    users = [{"id": f"op{i}", "name": f"מפעיל {i}", "role": "operator"} for i in range(3)] + \
            [{"id": "v1", "name": "צופה", "role": "viewer"}]
    ev, _ = adopt.events_from([{"ts": _t(NOW), "caller": "auth", "tool": "login", "args": {"user": u["id"], "ok": True}}
                               for u in users], [], [], [], users)
    s = adopt.summarize(ev, users, NOW, {u["id"]: "תפעול" if u["role"] == "operator" else "הנהלה" for u in users})
    v = adopt.view_for(s, {"id": "v1", "role": "viewer"})
    assert [g["key"] for g in v["by_role"]] == ["operator"] and v["by_role"][0]["users"] == 3 and v["by_role_hidden"] == 1
    assert [g["key"] for g in v["by_dept"]] == ["תפעול"] and v["by_dept_hidden"] == 1
    assert "viewer" not in json.dumps(v["by_role"])


# ---------------------------------------------------------------- before / after
def test_before_after_finds_a_known_step():
    before = [100 + (i % 3 - 1) * 0.5 for i in range(24)]
    after = [110 + (i % 3 - 1) * 0.5 for i in range(48)]
    r = adopt.before_after(before, after)
    assert r["status"] == "measured" and r["before"] == pytest.approx(100) and r["after"] == pytest.approx(110)
    assert r["pct"] == pytest.approx(10.0) and r["n_before"] == 24 and r["n_after"] == 48


def test_before_after_waits_for_a_full_window():
    r = adopt.before_after([100] * 24, [110] * 30)
    assert r == {"status": "too_soon", "n_before": 24, "n_after": 30, "hours_left": 18}
    assert adopt.before_after([100] * 5, [110] * 48)["status"] == "no_before"


def test_windows_are_the_chemicals_screens():
    """bisect_right, as chem.cleanings: the clean's own hour, when it is still a running hour, is in 'before'."""
    pts = [(f"2026-01-01T{h:02d}:00", {"h": h}) for h in range(24)]
    b, a = adopt.windows(pts, "2026-01-01T10:00", before_n=3, after_n=2)
    assert [p[1]["h"] for p in b] == [8, 9, 10] and [p[1]["h"] for p in a] == [11, 12]
    b, a = adopt.windows(pts, "2026-01-01T10:30", before_n=3, after_n=2)
    assert [p[1]["h"] for p in b] == [8, 9, 10] and [p[1]["h"] for p in a] == [11, 12]


def test_cip_effects_equal_the_chemicals_screen_and_price_at_the_tariff(con):
    out = adopt.cip_effects(con)
    n = con.execute("SELECT COUNT(*) FROM events WHERE type='CIP'").fetchone()[0]
    assert len(out["cleans"]) == n and out["measured"] >= 1
    assert out["chem_ils_per_clean"] == chem.dosing(con)["cip"]["per_clean_ils"]
    sched = tariff.schedule("hv")
    lo, hi = min(v for s in sched["rates"].values() for v in s.values()), max(v for s in sched["rates"].values() for v in s.values())
    for c in out["cleans"]:
        if c["status"] != "measured":
            continue
        assert 5 < c["npf_pct"] < 20 and c["n_after"] == adopt.AFTER_H and c["n_before"] == adopt.BEFORE_H
        assert c["kwh_window"] == round((c["sec_before"] - c["sec_after"]) * c["m3_window"]) or \
            abs(c["kwh_window"] - (c["sec_before"] - c["sec_after"]) * c["m3_window"]) < 0.01 * c["m3_window"]
        assert lo * c["kwh_window"] - 1 <= c["ils_window"] <= hi * c["kwh_window"] + 1
        assert c["window_before"][1] <= c["ts"] < c["resumed"] and c["hours_offline"] > 0
        xs = [p["h"] for p in c["series"]]
        assert xs == sorted(xs) and max(h for h in xs if h <= 0) <= 0 < min(h for h in xs if h > 0)
    assert "נחסך" not in json.dumps(out, ensure_ascii=False) and "חיסכון" not in json.dumps(out, ensure_ascii=False)


def test_a_clean_without_48_hours_after_is_too_soon(con):
    last = con.execute("SELECT train, ts FROM events WHERE type='CIP' ORDER BY ts DESC LIMIT 1").fetchone()
    cut = (datetime.fromisoformat(last["ts"]) + timedelta(hours=simulator.CIP_HOURS + 20)).isoformat(timespec="minutes")
    mem = sqlite3.connect(":memory:")
    con.backup(mem)
    mem.row_factory = sqlite3.Row
    mem.execute("DELETE FROM readings WHERE ts > ?", (cut,))
    out = adopt.cip_effects(mem)
    c = next(x for x in out["cleans"] if x["ts"] == last["ts"] and x["train"] == last["train"])
    assert c["status"] == "too_soon" and 0 < c["n_after"] < adopt.AFTER_H and c["hours_left"] == adopt.AFTER_H - c["n_after"]
    assert "npf_pct" not in c and "ils_window" not in c                    # no number from half a window
    assert out["too_soon"] == 1
    mem.close()


def test_ledger_measures_nothing_it_only_estimates(con, stores, monkeypatch):
    monkeypatch.setattr("plant_copilot.auth.list_users", lambda: USERS)
    _known_records(stores)
    v = adopt.value(con, adopt.adoption(now=NOW))
    led = v["ledger"]
    from plant_copilot import hub

    pf = [x for x in hub.portfolio(con)["items"] if x["value_ils"]]
    assert led["claimed_ils_year"] == sum(x["value_ils"] for x in pf)    # the hub's own estimates, reused
    assert led["measured_ils_year"] == 0 and led["measured_pct"] == 0
    rows = {r["id"]: r for r in led["rows"]}
    assert rows["cip"]["status"] == "measured" and rows["cip"]["estimate_ils_year"] is None
    assert "הפרש אנרגיה בחלון המדידה (48 שעות)" in rows["cip"]["measured"] and adopt.CIP_WHY in rows["cip"]["measured"]
    assert all(rows[x["id"]]["status"] == "estimate" and rows[x["id"]]["needed"] for x in pf)
    appr = [r for r in led["rows"] if r["kind"] == "approved"]
    assert [r["id"] for r in appr] == ["ap-1"] and appr[0]["status"] == "not_measurable"
    assert "לא מיישמת" in appr[0]["measured"] and appr[0]["needed"] == adopt.APPROVED_NEEDED["dosing"]
    assert led["counts"]["not_measurable"] == 1
    assert "eng-rag" in rows and "שאלות לעוזר המסמכים בהדגמה: 1, מ-1 מתוך 4" in rows["eng-rag"]["use"]


def test_the_simulator_takes_no_input_from_the_approvals_center():
    """The screen says an approved change has no effect to measure: the simulator imports nothing but its
    config and the sea, so nothing decided in the approvals center can reach it."""
    src = (config.ROOT / "src" / "plant_copilot" / "simulator.py").read_text(encoding="utf-8")
    local = set(re.findall(r"^from \.(\w*) import|^from \. import (\w+)", src, re.M))
    mods = {m for pair in local for m in pair if m}
    assert mods <= {"config", "sea"}, mods


def test_every_audited_proposal_or_decision_is_known():
    """Every route that files or decides a request writes an audit line; that line is what is counted (it survives
    a demo reset), so every such tool must be in STORE_ACTS."""
    names = set()
    for f in (config.ROOT / "src" / "plant_copilot").glob("*.py"):
        names |= set(re.findall(r'governance\.audit\(\s*"([a-z_]+_(?:proposal|request|decision))"', f.read_text(encoding="utf-8")))
    assert names and names <= adopt.STORE_TOOLS, names - adopt.STORE_TOOLS


# ---------------------------------------------------------------- API
@pytest.fixture(scope="module")
def client():
    """One app for the API tests (its historian file stays open while it runs)."""
    from fastapi.testclient import TestClient

    from plant_copilot import web

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PLANT_TICKER", "0")
        mp.setenv("PLANT_OPCUA", "0")
        mp.setenv("PLANT_DEMO_CONTROLS", "1")
        mp.setattr(web, "build_history",
                   lambda offline=False: build_history(path=config.DATA_DIR / "web_adopt.db", offline=True, end=END))
        with TestClient(web.app) as c:
            h = lambda u, pin: {"Authorization": "Bearer " + c.post("/api/login", json={"user": u, "pin": pin}).json()["token"]}  # noqa: E731
            yield c, {"noa": h("noa", "4444"), "dana": h("dana", "1111"), "yossi": h("yossi", "3333")}


def test_api_every_role_reads_and_no_route_writes(client):
    c, H = client
    assert c.get("/api/adopt").status_code == 401
    snap = lambda: {p.name: p.read_bytes() for p in config.DATA_DIR.iterdir() if p.is_file() and p.suffix != ".db-journal"}  # noqa: E731
    before = snap()
    v = c.get("/api/adopt", headers=H["noa"])
    assert v.status_code == 200
    v = v.json()
    a = v["adoption"]
    assert not a["can_see_names"] and a["me"] == "noa" and [p["name"] for p in a["people"]] == ["נועה ברק"]
    assert a["active_7"] >= 3                                             # the three sign-ins above
    assert v["value"]["ledger"]["rows"] and v["value"]["cip"]["cleans"]
    y = c.get("/api/adopt/adoption", headers=H["yossi"]).json()
    assert y["can_see_names"] and "יוסי כהן" in {p["name"] for p in y["people"]}
    assert "לא להערכת עובדים" in y["privacy"]["purpose"] and y["privacy"]["who_sees"].startswith("מהנדס")
    assert {p["role"] for p in c.get("/api/adopt/adoption?role=operator", headers=H["yossi"]).json()["people"]} == {"operator"}
    assert c.get("/api/adopt/adoption?role=admin", headers=H["yossi"]).status_code == 422
    assert c.get("/api/adopt/value", headers=H["dana"]).status_code == 200
    for m in ("post", "put", "delete"):
        assert getattr(c, m)("/api/adopt", headers=H["yossi"]).status_code == 405
    assert snap() == before                                               # no route wrote a byte: no audit line, no store


def test_api_below_engineer_no_route_names_anyone_else(client):
    """As viewer and as operator, the JSON of all three routes holds no other user's id, name or pseudonym and no
    per-person time; ?role= gives the same totals, not a narrower list."""
    from plant_copilot import auth

    c, H = client
    users = auth.list_users()
    # acts of others at known minutes, so their times would be findable if they leaked
    stamps = [NOW - timedelta(days=2, minutes=17 + i) for i in range(len(users))]
    _audit(config.AUDIT_PATH, [{"ts": _t(t), "caller": "human", "tool": "submit_idea", "args": {"by": u["name"]}}
                               for t, u in zip(stamps, users)])
    log_minutes = {json.loads(x)["ts"][:16] for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines() if x.strip()}
    for me in ("noa", "dana"):
        mine = next(u for u in users if u["id"] == me)
        own_minutes = {json.loads(x)["ts"][:16] for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines()
                       if x.strip() and me in x or mine["name"] in x}
        bodies = [c.get(p, headers=H[me]).json() for p in ("/api/adopt", "/api/adopt/adoption", "/api/adopt/value")]
        bodies.append(c.get("/api/adopt/adoption?role=engineer", headers=H[me]).json())
        assert bodies[3]["people"] == bodies[1]["people"] and bodies[3]["filter_role"] is None
        for b in bodies:
            txt = json.dumps(b, ensure_ascii=False)
            for u in users:
                if u["id"] == me:
                    continue
                for bad in (f'"{u["id"]}"', u["name"], _pseudo(u["id"]), _pseudo(u["name"])):
                    assert bad not in txt, (me, bad)
            for m in log_minutes - own_minutes:
                assert m not in txt, (me, m)
        a = bodies[1]
        assert [p["id"] for p in a["people"]] == [me] and a["never_signed_in"] == []
        assert "המדידה היא לתכנון הדרכה, לא להערכת עובדים." == a["privacy"]["purpose"]
        assert a["privacy"]["anonymity"].startswith(f"עם {len(users)} משתמשים אין אנונימיות")


def test_a_demo_reset_leaves_the_counts(client):
    """Proposals and decisions are counted from the audit line, which a reset keeps; the reset empties the stores."""
    c, H = client
    r = c.post("/api/chem/propose", json={"chemical": "sbs"}, headers=H["dana"])
    assert r.status_code == 200, r.text
    d = c.post(f"/api/approvals/{r.json()['id']}/decide", json={"verdict": "approve"}, headers=H["yossi"])
    assert d.status_code == 200, d.text
    pick = lambda a: ({p["id"]: (p["counts_30"]["proposal"], p["counts_30"]["decision"]) for p in a["people"]},  # noqa: E731
                      {f["id"]: f["count_30"] for f in a["features_used"]})
    before = pick(c.get("/api/adopt/adoption", headers=H["yossi"]).json())
    assert before[0]["dana"][0] >= 1 and before[0]["yossi"][1] >= 1
    assert c.post("/api/demo/reset", headers=H["yossi"]).status_code == 200
    a = c.get("/api/adopt/adoption", headers=H["yossi"]).json()
    assert {x["id"]: x["records"] for x in a["sources"]}["approvals"] == 0   # the store is empty now
    assert pick(a) == before
    assert "demo" not in {f["id"] for f in a["features_used"]} and a["skipped"]["demo_controls"] >= 1


def test_cip_numbers_equal_the_chemicals_api(client):
    c, H = client
    mem = c.get("/api/chem/membranes", headers=H["noa"]).json()
    theirs = {(t, x["ts"]): x for t, v in mem["trains"].items() for x in v["cleanings"]}
    ours = c.get("/api/adopt/value", headers=H["noa"]).json()["cip"]["cleans"]
    assert ours and len(ours) == len(theirs)
    for x in ours:
        t = theirs[(x["train"], x["ts"])]
        if x["status"] == "measured":
            assert t["status"] == "ok" and x["npf_pct"] == t["npf_recovered_pct"]   # exact: one number per clean
        if t.get("status") == "ok":
            assert x["chem_screen_pct"] == t["npf_recovered_pct"]
