"""AI tool selection and pilots: the weighted score and its arithmetic on a 0..100 scale ((s-1)/4), normalised
weights with a minimum sum, the knock-out rule that beats any score, conditions that depend on the contract, a
recommendation that changes with the use case, hostile weights, pilots derived from the portfolio with measured
values only where the system computes them (and the same backtest the implementation page quotes), proxies that
never decide alone, the go / change / stop rule on the real calendar, roles and the pilot decision request in the
approvals center (duplicate, returned, approved for the same gate)."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta

import pytest

from plant_copilot import aitools, approvals, config, hub
from plant_copilot.simulator import build_history

END = datetime(2026, 11, 30, 12)
TODAY = date(2026, 12, 2)
SPEC = json.loads((config.ROOT / "data" / "aitools.json").read_text(encoding="utf-8"))
PLANS = json.loads((config.ROOT / "data" / "aitools_pilots.json").read_text(encoding="utf-8"))
CRIT = [c["id"] for c in SPEC["criteria"]]
USE_CASES = [u["id"] for u in SPEC["use_cases"]]


@pytest.fixture(scope="module", autouse=True)
def data_dir(tmp_path_factory):
    """Own temp data dir (approvals, audit, ask log, portfolio moves); the previous settings come back afterwards."""
    saved = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("aitools")
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = d, d / "historian.db", d / "audit.jsonl"
    yield d
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = saved


def _evals(name):
    return json.loads((config.ROOT / "evals" / f"{name}.json").read_text(encoding="utf-8"))


def _many():
    bt = _evals("backtest")
    return bt.get("many_cycles") or bt


# ---------------------------------------------------------------- the weighted score
def test_score_maps_1_to_5_onto_0_to_100_and_is_the_weighted_mean():
    assert SPEC["_note"] and "לדוגמה" in SPEC["_note"] and PLANS["_note"]
    for uc in SPEC["use_cases"]:
        ev = aitools.evaluate(uc["id"])
        w = {k: float(uc["weights"][k]) for k in CRIT}
        assert ev["weights"] == w and ev["weights_sum"] == sum(w.values())
        for o, r in zip(SPEC["options"], ev["rows"]):
            exact = 100 * sum(w[k] * (o["scores"][k]["s"] - 1) for k in CRIT) / (4 * sum(w.values()))
            assert r["id"] == o["id"] and r["score"] == int(exact + 0.5)                 # half up, as on paper
            assert abs(sum(r["parts"].values()) - exact) < 0.5                       # the stacked parts add up to it
            assert all(1 <= r["scores"][k]["s"] <= 5 and r["scores"][k]["why"] for k in CRIT)   # a reason for each
    by = {uc: {r["id"]: r["score"] for r in aitools.evaluate(uc)["rows"]} for uc in USE_CASES}
    # hand-computed, e.g. classified docs, local model: (30·4+25·1+15·3+10·1+10·0+10·4)/(4·100)·100 = 60
    assert by["classified_docs"] == {"suite_assistant": 48, "api_own_code": 70, "local_open": 60, "managed_agent": 46}
    assert by["office_drafting"] == {"suite_assistant": 64, "api_own_code": 59, "local_open": 40, "managed_agent": 53}
    assert by["ops_agent"] == {"suite_assistant": 40, "api_own_code": 75, "local_open": 60, "managed_agent": 48}
    assert aitools.score({"a": 5, "b": 1}, {"a": 1.0, "b": 0.0}) == 100 and aitools.score({"a": 1}, {"a": 3.0}) == 0
    assert aitools.score({"a": 3}, {"a": 1.0}) == 50 and aitools.half_up(52.5) == 53 and aitools.half_up(47.5) == 48
    ev = aitools.evaluate("ops_agent")
    assert any("(ציון − 1)" in x and "נותן 0" in x and "נותן 100" in x for x in ev["rules"])   # the text says the same


def test_example_attributes_do_not_lean_to_the_hubs_own_design():
    o = {x["id"]: x for x in SPEC["options"]}
    assert o["api_own_code"]["attrs"]["data_location"] == "tenant"                        # can run in the org's own tenant
    loc_rank = {"on_site": 2, "tenant": 1, "vendor_cloud": 0}
    for a in o.values():
        for b in o.values():
            if loc_rank[a["attrs"]["data_location"]] > loc_rank[b["attrs"]["data_location"]]:
                assert a["scores"]["security"]["s"] > b["scores"]["security"]["s"], (a["id"], b["id"])
    assert o["local_open"]["scores"]["speed"]["s"] == 1                                    # hardware purchase and hardening
    assert SPEC["attributes"]["own_audit"]["values"]["contract"] == "תלוי בחוזה"
    assert {x["attrs"]["own_audit"] for x in o.values()} == {"yes", "contract"}
    assert "אבטחת מידע" in SPEC["requirements_note"] and aitools.evaluate("ops_agent")["requirements_note"]


def test_weights_that_do_not_sum_to_100_are_normalised_and_a_sum_below_1_is_refused():
    base = aitools.evaluate("ops_agent")
    double = aitools.evaluate("ops_agent", {k: 2 * v for k, v in base["weights"].items()})
    assert [r["score_exact"] for r in double["rows"]] == [r["score_exact"] for r in base["rows"]]
    assert double["normalised"] and not base["normalised"] and double["weights_sum"] == 200
    half = aitools.evaluate("ops_agent", {"security": 10, "quality": 10, "integration": 15, "cost": 5, "speed": 5, "exit": 5})
    assert half["weights_sum"] == 50 and abs(sum(half["weights_pct"].values()) - 100) < 0.5
    assert [r["score_exact"] for r in half["rows"]] == [r["score_exact"] for r in base["rows"]]
    partial = aitools.evaluate("ops_agent", {"cost": 40})                      # the others keep the use case's default
    assert partial["weights"]["cost"] == 40 and partial["weights"]["integration"] == 30 and partial["weights_sum"] == 130
    with pytest.raises(ValueError):
        aitools.evaluate("ops_agent", {k: 0 for k in CRIT})
    with pytest.raises(ValueError):
        aitools.evaluate("ops_agent", {k: (0.5 if k == "cost" else 0) for k in CRIT})      # below the minimum sum
    assert aitools.evaluate("ops_agent", {k: (1 if k == "cost" else 0) for k in CRIT})["weights_sum"] == 1


def test_knockout_beats_a_high_score_whatever_the_weights():
    ev = aitools.evaluate("classified_docs")
    rows = {r["id"]: r for r in ev["rows"]}
    top = max(ev["rows"], key=lambda r: r["score_exact"])
    assert top["id"] == "api_own_code" and not top["eligible"] and "המידע לא יוצא מהאתר" in top["failed"]
    assert ev["recommendation"]["id"] == "local_open" and rows["local_open"]["eligible"] and ev["eligible_count"] == 1
    assert any("API עם קוד שלנו" in x and "לא מומלצת" in x for x in ev["recommendation"]["why"])
    # all the weight on quality: the API option scores 100 and the local model 25, and it is still not recommended
    q = aitools.evaluate("classified_docs", {k: (100 if k == "quality" else 0) for k in CRIT})
    qr = {r["id"]: r for r in q["rows"]}
    assert qr["api_own_code"]["score"] == 100 and qr["local_open"]["score"] == 25
    assert q["recommendation"]["id"] == "local_open"
    for r in ev["rows"]:  # every failed requirement names the option's attribute and why
        assert r["eligible"] == all(c["ok"] for c in r["checks"]) and all(c["why"] and c["value_he"] for c in r["checks"])


def test_recommendation_changes_with_the_use_case_and_conditions_are_shown():
    rec = {uc: aitools.evaluate(uc)["recommendation"] for uc in USE_CASES}
    assert {k: v["id"] for k, v in rec.items()} == {"classified_docs": "local_open", "office_drafting": "suite_assistant",
                                                    "ops_agent": "api_own_code"}
    assert {k: v["score"] for k, v in rec.items()} == {"classified_docs": 60, "office_drafting": 64, "ops_agent": 75}
    ops = {r["id"]: r for r in aitools.evaluate("ops_agent")["rows"]}
    assert not ops["suite_assistant"]["eligible"]                                           # no tools
    assert ops["managed_agent"]["eligible"] and ops["managed_agent"]["conditions"]          # audit export: by contract
    assert any(c["cond"] and c["value_he"] == "תלוי בחוזה" for c in ops["managed_agent"]["checks"])
    assert all(r["eligible"] for r in aitools.evaluate("office_drafting")["rows"])          # only weights decide there
    with pytest.raises(KeyError):
        aitools.evaluate("nuclear_codes")


def test_no_option_meets_the_requirements_gives_no_recommendation(tmp_path):
    sp = json.loads(json.dumps(SPEC))
    sp["use_cases"][0]["requirements"].append({"id": "x", "label": "דרישה שאף אחד לא עומד בה", "attr": "sso", "allowed": [False]})
    p = tmp_path / "aitools.json"
    p.write_text(json.dumps(sp, ensure_ascii=False), encoding="utf-8")
    ev = aitools.evaluate(sp["use_cases"][0]["id"], path=p)
    assert ev["recommendation"] is None and ev["eligible_count"] == 0 and all(not r["eligible"] for r in ev["rows"])


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), -1, -0.5, 101, 1e308, 10 ** 400, "30", "", True,
                                 None, [30], {"v": 30}])
def test_hostile_weight_values_are_refused(bad):
    with pytest.raises(ValueError):
        aitools.check_weights({"security": bad}, {k: 10.0 for k in CRIT})


def test_hostile_weight_containers_are_refused():
    d = {k: 10.0 for k in CRIT}
    for bad in ([1, 2], "security=30", 5, {"unknown": 5}, {"__proto__": 1}):
        with pytest.raises(ValueError):
            aitools.check_weights(bad, d)
    assert aitools.check_weights(None, d) == d and aitools.check_weights({}, d) == d
    assert aitools.check_weights({"security": 0, "exit": 100}, d)["exit"] == 100.0       # the bounds themselves pass


# ---------------------------------------------------------------- pilots
def test_pilots_are_the_portfolio_initiatives_in_poc_or_pilot():
    items = {x["id"]: x for x in hub._portfolio_raw()["items"]}
    out = aitools.pilots(today=TODAY)
    live = {x["id"]: x for x in items.values() if x["stage"] in ("poc", "pilot")}
    assert {p["initiative"] for p in out["pilots"]} | {u["id"] for u in out["unplanned"]} == set(live)
    assert len({p["id"] for p in out["pilots"]}) == len(out["pilots"])                      # ids are unique
    for p in out["pilots"]:
        it = items[p["initiative"]]
        assert p["name"].startswith(it["name"]) and p["owner"] == it["owner"] and p["stage"] in ("poc", "pilot")
        assert p["gate_he"].count(".") == 2 and p["days_to_gate"] == (date.fromisoformat(p["gate"]) - TODAY).days
        assert p["measured"] == sum(c["status"] != "not_measured" for c in p["criteria"])
    assert out["today_he"] == "02.12.2026" and "לא זמן המתקן" in out["clock_he"]
    # an engineer moves one initiative on to validation: it leaves the list and says where it went
    (config.DATA_DIR / "portfolio_stage.json").write_text(json.dumps({"ops-cip": {"stage": "validation", "by": "t", "at": "x"}}),
                                                          encoding="utf-8")
    try:
        moved = aitools.pilots(today=TODAY)
        assert not {"ops-cip-a", "ops-cip-b"} & {p["id"] for p in moved["pilots"]}
        assert [m["id"] for m in moved["moved_out"]] == ["ops-cip"]                         # once, not once per track
        with pytest.raises(KeyError):
            aitools.proposal("ops-cip-b")
    finally:
        (config.DATA_DIR / "portfolio_stage.json").unlink()


def test_cip_pilot_reads_the_many_cycles_backtest_and_the_written_gate():
    pl = {p["id"]: p for p in aitools.pilots(today=TODAY)["pilots"]}
    mc = _many()
    b, a = pl["ops-cip-b"], pl["ops-cip-a"]
    cb, ca = {x["id"]: x for x in b["criteria"]}, {x["id"]: x for x in a["criteria"]}
    assert cb["error"]["value"] == mc["by_train_horizon"]["B"]["7_to_14_days_ahead"]["mae_days"]
    assert ca["error"]["value"] == mc["by_train_horizon"]["A"]["7_to_14_days_ahead"]["mae_days"]
    for c in (cb["error"], ca["error"]):
        assert "ממוצע" in c["detail"] and "חציון" in c["detail"] and "שבוע עד שבועיים" in c["detail"]   # labelled exactly
        assert "51 ניקויים, 2,968 חיזויים" in c["source"] and "מדומה" in c["source"]
    ctx = b["context"][0]
    assert ctx["value"] == mc["overall"]["in_window_pct"] and ctx["n_shown"] == "51 ניקויים, 2,968 חיזויים"
    # the target comes from the gate already written in the implementation plan, not a second one
    plan = json.loads(config.IMPLEMENTATION_PATH.read_text(encoding="utf-8"))
    gate = next(r for r in plan["rollout"] if r["stage"] == "2. פיילוט קו B")
    assert b["gate_basis"]["gate"] == gate["gate"] and "5 ימים" in gate["gate"]
    assert cb["error"]["target"] == ca["error"]["target"] == 5
    res = _evals("results")
    assert cb["eval"]["value"] == sum(r["decision"] == "GO" for r in res["runs"]) and cb["eval"]["target"] == 3
    # the written rule, applied as it is: line B continues, line A stops
    assert b["decision"] == "change" and a["decision"] == "stop"
    assert cb["safe"]["label"] == "אף המלצה (ניקוי ומשאבה) לא חצתה גבול"


def test_measured_only_where_the_system_computes_it_and_equal_to_the_source():
    pl = {p["id"]: p for p in aitools.pilots(today=TODAY)["pilots"]}
    plan = {(p.get("id", p["initiative"]), c["id"]): c for p in PLANS["pilots"] for c in p["criteria"]}
    for p in pl.values():
        for c in p["criteria"]:
            if plan[(p["id"], c["id"])]["metric"] is None:          # nothing computes it: no number on the screen
                assert c["status"] == "not_measured" and c["value"] is None and c["needed"]
            else:
                assert c["status"] in ("pass", "fail") and c["value"] is not None and c["source"] and c["n_shown"]
    ag, bl = _evals("agent_eval"), _evals("blind_test")
    c = {x["id"]: x for x in pl["ops-brief"]["criteria"]}
    sb = ag["grounded_writing"]["shift_brief"]
    assert c["grounded"]["value"] == sb["grounded_pct"] and c["grounded"]["n_shown"] == f"{sb['grounded']}/{sb['runs']} טקסטים"
    assert c["cost"]["value"] == pytest.approx(sb["cost_usd"] / sb["runs"])
    safe = {x["id"]: x for x in pl["ops-cip-b"]["criteria"]}["safe"]
    assert safe["value"] == ag["decision_replay"]["violations"] and str(ag["decision_replay"]["points"]) in safe["n_shown"]
    c = {x["id"]: x for x in pl["mnt-pump"]["criteria"]}
    assert c["detect"]["value"] == bl["detection_rate_pct"] and c["false"]["value"] == bl["false_alarms_per_30_days"]
    for k in ("detect", "false"):   # sensor and process faults, not pump efficiency: a proxy, never a must
        assert c[k]["proxy"] and not c[k]["must"] and "מדד עקיף" in c[k]["status_he"] and c[k]["proxy_why"]
    assert "לא נצילות משאבה" in c["detect"]["label"] and all(t in c["detect"]["detail"] for t in bl["by_type"])
    leak = {x["id"]: x for x in pl["eng-rag"]["criteria"]}["leak"]
    from plant_copilot import docs_rag
    assert leak["value"] == sum(d["level"] == "confidential" for d in docs_rag.catalog("viewer")) == 0
    assert "מתוך" in leak["n_shown"]
    assert pl["eng-rag"]["tool"]["option"] == "מודל מקומי" and pl["ops-brief"]["tool"]["option"] == "API עם קוד שלנו"
    assert pl["ops-cip-b"]["tool"]["use_case"] is None                                      # code, no model to choose


def test_go_change_stop_rule_with_proxies_and_the_real_calendar():
    def c(status, must=True, v=None, proxy=False):
        return {"label": "x", "must": must, "proxy": proxy, "status": status, "value_shown": str(v), "target_shown": "≥ 1",
                "unit_he": ""}
    gate, before, after = date(2027, 1, 1), date(2026, 12, 1), date(2027, 1, 2)
    assert aitools.decide([c("pass"), c("pass", False)], gate, before)[0] == "go"
    assert aitools.decide([c("pass"), c("fail", False, 0)], gate, before)[0] == "change"          # optional fails
    assert aitools.decide([c("pass"), c("not_measured")], gate, before)[0] == "change"            # still measuring
    assert aitools.decide([c("fail", True, 0), c("pass")], gate, before)[0] == "stop"             # a must fails
    assert aitools.decide([c("fail", True, 0), c("not_measured")], gate, before)[0] == "stop"
    d, why = aitools.decide([c("pass"), c("not_measured")], gate, after)                          # past the gate
    assert d == "stop" and "השער" in why[0] and "תאריך היום" in why[0] and "לא זמן המתקן" in why[0]
    assert aitools.decide([c("pass"), c("not_measured", False)], gate, after)[0] == "change"       # only an optional is open
    # proxies: a pass never makes go alone, a fail never stops
    assert aitools.decide([c("pass", False, proxy=True)], gate, before)[0] == "change"
    assert aitools.decide([c("fail", False, 0, proxy=True), c("not_measured")], gate, before)[0] == "change"
    assert aitools.decide([c("pass", False, proxy=True), c("pass")], gate, before)[0] == "go"
    got = {p["id"]: p["decision"] for p in aitools.pilots(today=TODAY)["pilots"]}
    assert got == {"ops-brief": "change", "ops-cip-b": "change", "ops-cip-a": "stop", "mnt-pump": "change", "eng-rag": "change"}
    # nothing flips by itself in the next days; after a gate passes, the reason says it was the calendar
    soon = {p["id"]: p["decision"] for p in aitools.pilots(today=TODAY + timedelta(days=2))["pilots"]}
    assert soon == got
    late = {p["id"]: p for p in aitools.pilots(today=date(2027, 1, 1))["pilots"]}
    assert late["ops-cip-b"]["decision"] == "stop" and all("תאריך היום" in r for r in late["ops-cip-b"]["reasons"])


def test_measured_section_reads_the_eval_files_and_this_servers_log():
    m = aitools.measured()
    res = _evals("results")
    assert m["eval"]["worst_pass_pct"] == round(100 * min(res["pass_rates"])) and m["eval"]["scenarios"] == len(res["results"])
    assert {x["model"] for x in m["eval"]["by_model"]} == set(res["routing"]["by_model"])
    assert m["live"]["calls"] == 0 and m["live"]["by_model"] == [] and m["live"]["p95_seconds"] is None
    assert any("אין קריאות למודל" in x for x in m["missing"])                               # says why, no number
    log = config.DATA_DIR / "ask_log.jsonl"
    log.write_text("\n".join(json.dumps(r) for r in [{"ts": "2026-01-01T10:00:00", "model": "m-small", "cost_usd": 0.001, "seconds": 1},
                                                      {"ts": "2026-01-01T10:01:00", "model": "m-large", "cost_usd": 0.02, "seconds": 3},
                                                      {"ts": "2026-01-01T10:02:00", "model": "m-large", "cost_usd": 0.03, "seconds": 5}]), encoding="utf-8")
    try:
        lv = aitools.measured()["live"]
        assert lv["calls"] == 3 and lv["by_model"][0] == {"model": "m-large", "calls": 2, "usd": 0.05}
        assert lv["daily_budget_usd"] == config.DAILY_BUDGET_USD and lv["spent_today_usd"] == 0   # those calls were not today
    finally:
        log.unlink()


def test_proposal_text_carries_the_numbers_the_gate_and_the_ref():
    pr = aitools.proposal("ops-cip-a", today=TODAY)
    assert pr["ref"] == "pilot:ops-cip-a:stop:2026-12-31" and pr["decision"] == "stop" and pr["risk"] == "נמוך"
    err = next(x for x in aitools.pilots(today=TODAY)["pilots"] if x["id"] == "ops-cip-a")["criteria"][0]
    assert any(err["value_shown"] in x and "לא עומד ביעד" in x for x in pr["evidence"])
    assert "⁦≤ 5⁩" in pr["evidence"][0]                                           # the inequality is isolated LTR
    assert any("2,968" in x for x in pr["evidence"]) and any("שער פיילוט קו B" in x or "פיילוט קו B" in x for x in pr["evidence"])
    pb = aitools.proposal("ops-cip-b", today=TODAY)
    assert any(x.startswith("טרם נמדד") and "חסר:" in x for x in pb["evidence"]) and "31.12.2026" in pb["request"]
    assert "לא זמן המתקן" in pb["request"]
    with pytest.raises(KeyError):
        aitools.proposal("no-such-pilot")
    # dates shown to people are dd.mm.yyyy, never ISO
    assert not any(re.search(r"\d{4}-\d{2}-\d{2}", x) for x in pr["evidence"] + pb["evidence"] + [pr["request"], pb["request"]])
    assert aitools._d("2026-12-01T13:48:00") == "01.12.2026" and aitools._d(None) == "" and aitools._d("bad") == ""


# ---------------------------------------------------------------- API, roles, approvals
def test_api_roles_hostile_weights_and_the_pilot_request(monkeypatch):
    from fastapi.testclient import TestClient

    from plant_copilot import web

    monkeypatch.setenv("PLANT_TICKER", "0")
    monkeypatch.setenv("PLANT_OPCUA", "0")
    monkeypatch.setattr(web, "build_history",
                        lambda offline=False: build_history(path=config.DATA_DIR / "web_aitools.db", offline=True, end=END))
    with TestClient(web.app) as c:
        h = lambda u, pin: {"Authorization": "Bearer " + c.post("/api/login", json={"user": u, "pin": pin}).json()["token"]}  # noqa: E731
        noa, dana, yossi, eiliya = h("noa", "4444"), h("dana", "1111"), h("yossi", "3333"), h("eiliya", "2222")
        assert c.get("/api/aitools").status_code == 401
        assert c.post("/api/aitools/score", json={"use_case": "ops_agent"}).status_code == 401
        v = c.get("/api/aitools", headers=noa).json()
        assert not v["can_propose"] and v["evaluation"]["recommendation"]["id"] == "local_open" and v["pilots"]["pilots"]
        assert c.get("/api/aitools?use_case=office_drafting", headers=noa).json()["evaluation"]["recommendation"]["id"] == "suite_assistant"
        assert c.get("/api/aitools?use_case=nope", headers=noa).status_code == 404
        assert c.get("/api/aitools?use_case=" + "x" * 41, headers=noa).status_code == 422
        # the in-window share is the same number the implementation page serves for the same backtest
        imp = c.get("/api/implementation", headers=noa).json()["backtest"]
        ctx = next(p for p in v["pilots"]["pilots"] if p["id"] == "ops-cip-b")["context"][0]
        assert ctx["value"] == (imp.get("many_cycles") or imp)["overall"]["in_window_pct"]
        # scoring is a read: a viewer may score
        ok = c.post("/api/aitools/score", json={"use_case": "ops_agent", "weights": {"cost": 40}}, headers=noa)
        assert ok.status_code == 200 and ok.json()["weights"]["cost"] == 40
        for body in ({"use_case": "ops_agent", "weights": {"cost": -5}}, {"use_case": "ops_agent", "weights": {"cost": 1e308}},
                     {"use_case": "ops_agent", "weights": {"cost": "40"}}, {"use_case": "ops_agent", "weights": {"cost": True}},
                     {"use_case": "ops_agent", "weights": {"cost": None}}, {"use_case": "ops_agent", "weights": {"cost": [1]}},
                     {"use_case": "ops_agent", "weights": {"hack": 1}}, {"use_case": "ops_agent", "weights": {k: 0 for k in CRIT}},
                     {"use_case": "ops_agent", "weights": {k: (0.5 if k == "cost" else 0) for k in CRIT}}):
            r = c.post("/api/aitools/score", json=body, headers=noa)
            assert r.status_code == 400, (body, r.status_code)
        for raw in ('{"use_case":"ops_agent","weights":{"cost":NaN}}', '{"use_case":"ops_agent","weights":{"cost":Infinity}}',
                    '{"use_case":"ops_agent","weights":{"cost":-Infinity}}', '{"use_case":"ops_agent","weights":{"cost":1' + "0" * 400 + "}}",
                    '{"use_case":"ops_agent","weights":{"cost":1e999}}'):
            r = c.post("/api/aitools/score", content=raw, headers=noa | {"Content-Type": "application/json"})
            assert r.status_code in (400, 422), (raw[:60], r.status_code)
        for body in ({"use_case": "ops_agent", "weights": [1, 2]}, {"use_case": "ops_agent", "weights": "x"}, {"weights": {}},
                     {"use_case": "x" * 41}, {"use_case": "ops_agent", "weights": {f"k{i}": 1 for i in range(30)}}):
            assert c.post("/api/aitools/score", json=body, headers=noa).status_code == 422, body
        assert c.post("/api/aitools/score", json={"use_case": "nope"}, headers=noa).status_code == 404
        # submitting a pilot decision: a viewer reads only
        assert c.post("/api/aitools/pilots/ops-cip-b/propose", headers=noa).status_code == 403
        for bad in ("nope", "ops-cip", "ops%25", "x" * 41):
            assert c.post(f"/api/aitools/pilots/{bad}/propose", headers=dana).status_code == 404, bad
        r = c.post("/api/aitools/pilots/ops-cip-b/propose", headers=dana)
        assert r.status_code == 200
        r = r.json()
        gate = r["gate"]
        assert r["id"].startswith("ap-") and r["status"] == "PENDING" and r["decision"] == "change"
        dup = c.post("/api/aitools/pilots/ops-cip-b/propose", headers=dana).json()
        assert dup["duplicate"] and dup["id"] == r["id"] and dup["open_decision"] == "change"   # once per pilot
        q = c.get("/api/approvals", headers=yossi).json()
        item = next(x for x in q["pending"] if x["id"] == r["id"])
        assert item["kind"] == "pilot" and item["ref"] == f"pilot:ops-cip-b:change:{gate}" and item["evidence"] and item["proposed_by"]
        st = c.get("/api/aitools", headers=dana).json()["proposals"]["ops-cip-b"]
        assert st["status"] == "PENDING" and st["item"] == r["id"] and st["decision"] == "change" and st["gate"] == gate
        # RETURNED: an engineer sends it back, the operator may submit a new one that names it
        assert c.post(f"/api/approvals/{r['id']}/decide", json={"verdict": "return"}, headers=yossi).status_code == 200
        assert c.get("/api/aitools", headers=dana).json()["proposals"]["ops-cip-b"]["status"] == "RETURNED"
        again = c.post("/api/aitools/pilots/ops-cip-b/propose", headers=dana).json()
        assert not again.get("duplicate") and again["id"] != r["id"] and again["replaces"] == r["id"]
        q = c.get("/api/approvals", headers=yossi).json()
        new = next(x for x in q["pending"] if x["id"] == again["id"])
        assert new["ref"] == f"pilot:ops-cip-b:change:{gate}:2" and any(r["id"] in x for x in new["evidence"])
        assert c.post("/api/aitools/pilots/ops-cip-b/propose", headers=dana).json()["id"] == again["id"]   # duplicate again
        # an open request whose decision differs from the rule's current one: the dialog shows the OPEN one
        m = aitools.proposal("mnt-pump")
        open_ = approvals.create("pilot", "test", "דנה", "t", "r", [], "נמוך", [], "a", ref=f"pilot:mnt-pump:stop:{m['gate']}")
        d = c.post("/api/aitools/pilots/mnt-pump/propose", headers=dana).json()
        assert d["duplicate"] and d["id"] == open_["id"] and d["open_decision"] == "stop" and d["decision"] == "change"
        assert d["rule_changed"] and "לעצור" in d["note"]
        # the proposer cannot approve: an engineer submits, the same engineer is refused, another approves
        e = c.post("/api/aitools/pilots/eng-rag/propose", headers=eiliya).json()
        assert c.post(f"/api/approvals/{e['id']}/decide", json={"verdict": "approve"}, headers=eiliya).status_code == 409
        assert c.post(f"/api/approvals/{e['id']}/decide", json={"verdict": "approve"}, headers=yossi).json()["status"] == "APPROVED"
        twice = c.post("/api/aitools/pilots/eng-rag/propose", headers=dana)
        assert twice.status_code == 409 and "כבר אושרה" in twice.json()["detail"]                 # same decision, same gate
        assert c.post(f"/api/approvals/{r['id']}/decide", json={"verdict": "approve"}, headers=dana).status_code == 403
        # the 409 guard reads the store itself, not the last 30 of the history: bury the approval under 40 others
        for i in range(40):
            x = approvals.create("doc_update", "test", "דנה", f"t{i}", "r", [], "נמוך", [], "a", ref=f"bury-{i}")
            approvals.decide(x["id"], "reject", "יוסי")
        assert c.post("/api/aitools/pilots/eng-rag/propose", headers=dana).status_code == 409
        # not pinned to a date: the page counts from the real calendar and applies the same rule
        live = c.get("/api/aitools", headers=noa).json()["pilots"]
        today = date.today()
        assert live["today"] == today.isoformat() and "לא זמן המתקן" in live["clock_he"]
        for p in live["pilots"]:
            g = date.fromisoformat(p["gate"])
            assert p["days_to_gate"] == (g - today).days
            assert p["decision"] == aitools.decide(p["criteria"], g, today)[0]
            if today > g and p["decision"] == "stop" and not any(cr["status"] == "fail" and cr["must"] for cr in p["criteria"]):
                assert all("תאריך היום" in x for x in p["reasons"])                              # the calendar is the reason
    audit = [json.loads(x) for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]
    props = [a for a in audit if a["tool"] == "aitools_pilot_decision"]
    assert [p["args"]["pilot"] for p in props] == ["ops-cip-b", "ops-cip-b", "ops-cip-b", "ops-cip-b", "mnt-pump", "eng-rag"]
    assert [p["args"]["duplicate"] for p in props] == [False, True, False, True, True, False]
    assert props[0]["args"]["item"] == r["id"] and props[0]["args"]["gate"] == gate and props[-1]["args"]["by"]
