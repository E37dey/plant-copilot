"""Sites screen: the wastewater teaching model, its analytics, the multi-site overview, roles and approvals."""

from __future__ import annotations

import json
import re
import statistics
from datetime import datetime, timedelta

import pytest

from plant_copilot import approvals, config, sites, tariff, tools, wwtp
from plant_copilot.simulator import build_history

END = datetime(2026, 11, 30, 12)
START = END - timedelta(days=90)          # what build_history writes as the history start
PERMIT = {"nh4_n_mgl_max": 10.0, "tss_mgl_max": 10.0}


@pytest.fixture(scope="module", autouse=True)
def historian(tmp_path_factory):
    """Own temp data dir and historian; the previous settings come back afterwards."""
    saved = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("sites")
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = d, d / "historian.db", d / "audit.jsonl"
    sim = build_history(path=config.DB_PATH, offline=True, end=END, seed=7)
    yield sim
    sim.con.close()
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = saved


def _rows(planted=True, end=END, seed=7):
    return wwtp.series(end, 14 * 24, seed, START, planted)


# ---------------------------------------------------------------- the model
def test_same_clock_and_seed_give_the_same_numbers():
    ts = END - timedelta(hours=30)
    a = wwtp.hour(ts, 7, START)
    wwtp._state.cache_clear(); wwtp._influent.cache_clear(); wwtp.flush.cache_clear()   # from scratch, not the cache
    b = wwtp.hour(ts, 7, START)
    assert a == b
    assert wwtp.hour(ts, 8, START) != a                            # the seed matters
    # a window ending later holds exactly the same values for the hours they share (no stored state)
    early, late = _rows(end=END - timedelta(hours=24)), _rows()
    shared = {r["ts"]: r for r in early}
    assert all(shared[r["ts"]] == r for r in late if r["ts"] in shared) and len(shared.keys() & {r["ts"] for r in late}) == 13 * 24


def test_clock_comes_from_the_historian():
    c = sites.plant_clock()
    assert c["available"] and c["start"] == START and c["as_of"] == END
    assert c["clock"] == (END + timedelta(hours=1)).isoformat(timespec="minutes")      # the top bar's clock: next hour
    d = sites.wwtp_detail()
    assert d["as_of"] == END.isoformat(timespec="minutes") and d["series"][-1]["ts"] == d["as_of"] and d["clock_from_historian"]
    assert d["clock"] == c["clock"] and d["clock_note"] is None


def test_magnitudes_are_those_of_a_municipal_plant():
    rows = _rows(planted=False)
    k = wwtp.analyse(rows, PERMIT, 7, START, planted=False)["kpis"]
    assert 27000 < k["treated_m3_per_day"] < 34000                 # design 30,000 m3/d
    assert 0.3 < k["kwh_per_m3"] < 0.8 and 50 < k["aeration_share_pct"] < 70
    assert all(1.5 <= r["do_mgl"] <= 2.5 for r in rows)            # clean plant: DO inside the band
    assert all(wwtp.AIR_MIN <= r["air_nm3h"] <= wwtp.AIR_MAX for r in rows)
    assert max(r["nh4_out_mgl"] for r in rows) < 3 and 2500 < statistics.mean(r["mlss_mgl"] for r in rows) < 3600
    assert max(r["tss_out_mgl"] for r in rows) < 6                 # dry weather: well under the example limit of 10


def test_more_load_removed_means_more_oxygen_and_more_power():
    endog = wwtp.ENDOG * 3200 * wwtp.V_AER / 1000
    prev = None
    for n_eff in (30, 50, 70, 90):
        ne, removed, od = wwtp._balance(n_eff, 900, 1250, 48, endog, 2.0)
        assert removed <= n_eff and ne <= 48
        assert od == pytest.approx(0.45 * 0.92 * 900 + 4.57 * removed + endog)
        air = wwtp.air_for(od, 2.0)
        if prev:
            assert removed > prev[0] and od > prev[1] and air > prev[2] and wwtp.E_BLOWER * air > wwtp.E_BLOWER * prev[2]
        prev = (removed, od, air)
    # the same demand needs more air at a higher DO (less driving force): the cost of over-aeration
    assert wwtp.air_for(500, 3.5) / wwtp.air_for(500, 2.0) == pytest.approx((8.5 - 2.0) / (8.5 - 3.5))
    # and in the hourly series: where the controller holds 2.0 mg/L, power follows the demand
    rows = [r for r in _rows(planted=False) if wwtp.AIR_MIN < r["air_nm3h"] < wwtp.AIR_MAX]
    assert statistics.correlation([r["o2_demand_kgh"] for r in rows], [r["blower_kw"] for r in rows]) > 0.99
    assert statistics.correlation([r["n_load_seen_kgh"] for r in rows], [r["blower_kw"] for r in rows]) > 0.8
    assert all(r["nh4_removed_kgh"] <= r["n_load_kgh"] * 1.25 + 5 for r in rows)


# ---------------------------------------------------------------- analytics
def test_the_two_planted_situations_are_found():
    rows = _rows()
    a = wwtp.analyse(rows, PERMIT, 7, START)
    kinds = {f["kind"] for f in a["findings"]}
    assert kinds == {"night_overaeration", "effluent_nh4_near_limit"}
    nh4 = a["permit"][0]
    assert 80 <= nh4["pct_of_limit"] < 100 and nh4["hours_over"] == 0 and nh4["margin"] > 0   # close, not over
    peak = datetime.fromisoformat(nh4["max_at"])
    rains = wwtp.rain_starts(peak - timedelta(hours=12), peak, START)
    assert len(rains) == 1 and rains[0] < peak                         # the peak follows a rain event
    f = next(x for x in a["findings"] if x["kind"] == "effluent_nh4_near_limit")
    assert "גשם" in f["title"] and f["after_rain"] and f["suggested_action"]
    assert not re.search(r"\d{4}-\d\d-\d\d", f["evidence"])           # dates as 19.11, never ISO
    assert a["permit"][1]["status"] == "ok" and a["permit"][1]["pct_of_limit"] < 80   # TSS, limit 10: not the story
    oa = next(x for x in a["findings"] if x["kind"] == "night_overaeration")
    assert a["overaeration"]["hours_of_day"] == [3, 4, 5] and oa["cost_estimate"]["hours_label"] == "03:00-06:00"
    assert all(int(h["ts"][11:13]) in (3, 4, 5) for h in a["overaeration"]["hours"])
    assert oa["cost_estimate"]["nights"] >= 13
    # the hours with the same high setpoint that the rule leaves out are named, with the reason
    assert [p["hour"] for p in a["overaeration"]["not_counted"]] == [23, 0, 1, 2]
    assert all(p["load_pct_of_avg"] >= 75 for p in a["overaeration"]["not_counted"]) and "23:00-03:00" in oa["why_not"]


def test_a_clean_period_gives_no_finding():
    a = wwtp.analyse(_rows(planted=False), PERMIT, 7, START, planted=False)
    assert a["findings"] == [] and a["recommendation"] is None
    early = wwtp.series(START + timedelta(days=40), 14 * 24, 7, START, planted=False)
    assert wwtp.analyse(early, PERMIT, 7, START, planted=False)["findings"] == []


def test_the_saving_is_the_what_if_of_the_proposed_change():
    rows = _rows()
    a = wwtp.analyse(rows, PERMIT, 7, START)
    rc = a["recommendation"]
    assert rc["change"]["hours_of_day"] == [3, 4, 5] and rc["change"]["from_mgl"] == 3.5 and rc["change"]["to_mgl"] == 2.0
    # run the model again here, with exactly the change the request proposes and nothing else
    change = (tuple(rc["change"]["hours_of_day"]), rc["change"]["to_mgl"])
    alt = wwtp.series(END, 14 * 24, 7, START, True, change)
    for r, x in zip(rows, alt):
        if r["hour"] not in change[0]:
            assert r["blower_kw"] == x["blower_kw"] and r["inflow_m3h"] == x["inflow_m3h"]   # only those hours change
        else:
            assert x["do_setpoint_mgl"] == 2.0 and x["blower_kw"] < r["blower_kw"]
    saved = sum(r["blower_kw"] - x["blower_kw"] for r, x in zip(rows, alt))
    nights = sum(1 for r in rows if r["hour"] in change[0]) / len(change[0])
    price = tariff.averages("hv")["off_peak_only_ils_kwh"]
    s = rc["saving"]
    assert s["saved_kwh_window"] == round(saved) and s["kwh_per_night"] == round(saved / nights)
    assert s["kwh_per_year"] == round(saved / nights * 365, -2)
    assert s["tariff_ils_per_kwh"] == price and s["ils_per_year"] == round(saved / nights * 365 * price, -2)
    assert s["ils_window"] == round(saved * price)
    # the effluent effect comes from the same run: the changed hours and the 7 hours after each
    lag = {(h + j) % 24 for h in change[0] for j in range(8)}
    rk = rc["effluent_risk"]
    assert rk["night_nh4_max_now"] == max(r["nh4_out_mgl"] for r in rows if r["hour"] in lag)
    assert rk["night_nh4_max_after"] == max(x["nh4_out_mgl"] for x in alt if x["hour"] in lag)
    assert rk["night_nh4_max_after"] >= rk["night_nh4_max_now"] and rk["after_pct_of_limit"] < 30
    assert len(rc["do_not_if"]) == 3
    # and the request carries the very same numbers as the screen
    pr = sites.proposal()
    d = sites.wwtp_detail()
    assert pr["saving"] == d["recommendation"]["saving"]
    assert f"{pr['saving']['kwh_per_year']:,.0f} kWh" in pr["request"] and f"₪{pr['saving']['ils_per_year']:,.0f}" in pr["request"]
    assert "03:00-06:00" in pr["title"] and sites.overview()["saving"] == pr["saving"]


def test_the_findings_hold_while_the_clock_runs():
    """Sweep the plant clock 45 days past the history end, 5 hours at a time: every window shows the rain event,
    near the limit and never over it, and the money does not jump."""
    money, peaks = [], []
    for h in range(0, 45 * 24 + 1, 5):
        rows = wwtp.series(END + timedelta(hours=h), 14 * 24, 7, START)
        a = wwtp.analyse(rows, PERMIT, 7, START)
        kinds = [f["kind"] for f in a["findings"]]
        assert kinds == ["night_overaeration", "effluent_nh4_near_limit"], h
        p = a["permit"][0]
        assert p["status"] == "near" and p["hours_over"] == 0 and a["permit"][1]["status"] == "ok", (h, p["max"])
        assert next(f for f in a["findings"] if f["kind"] == "effluent_nh4_near_limit")["after_rain"]
        assert a["recommendation"]["change"]["hours_of_day"] == [3, 4, 5]
        money.append(a["recommendation"]["saving"]["ils_per_year"])
        peaks.append(p["max"])
    assert max(money) / min(money) < 1.02, (min(money), max(money))
    assert max(abs(x - y) for x, y in zip(money, money[1:])) <= 200
    assert 8.0 <= min(peaks) and max(peaks) < 9.5


@pytest.mark.parametrize("seed", range(1, 13))
def test_the_rain_peak_is_near_the_limit_for_any_seed(seed):
    for end in (END, END + timedelta(days=17, hours=7)):
        rows = wwtp.series(end, 14 * 24, seed, START)
        a = wwtp.analyse(rows, PERMIT, seed, START)
        p = a["permit"][0]
        assert p["status"] == "near" and 80 <= p["pct_of_limit"] < 95, (seed, end, p["max"])
        assert {f["kind"] for f in a["findings"]} == {"night_overaeration", "effluent_nh4_near_limit"}


# ---------------------------------------------------------------- the overview
def test_site_a_kpis_are_what_the_existing_tools_return():
    a = sites.site_a()
    ps = tools.call("production_summary", {"days": 14}, caller="test")
    an = tools.call("anomalies", {"days": 14}, caller="test")
    pc = tools.call("permit_check", {"days": 14}, caller="test")
    st = tools.call("plant_status", {}, caller="test")
    assert a["kpis"]["volume_m3_per_day"] == round(ps["production_m3"] / 14) and a["days_present"] == 14
    assert a["kpis"]["kwh_per_m3"] == ps["sec_kwh_m3"]
    assert a["kpis"]["open_findings"] == len({(f["train"], f["kind"]) for f in an["findings"]}) > 0
    worst = max(pc["trains"], key=lambda t: t["pct_of_limit"])
    assert a["kpis"]["permit_pct"] == worst["pct_of_limit"] and a["permit"]["status"] == worst["status"]  # the tool's own
    assert "ממוצע" in a["permit"]["stat_he"]
    assert a["as_of"] == st["as_of"]
    due = sorted(f["cip_due"] for f in (tools.call("fouling_forecast", {"train": t}, caller="test") for t in "AB") if f.get("cip_due"))
    assert [x["date"] for x in a["details"]["next_cip"]] == due
    assert not re.search(r"\d{4}-\d\d-\d\d", a["next"])
    # every number of site A went through the tool registry, under the plug-in's name, and was audited
    log = [json.loads(x) for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines()]
    assert {x["tool"] for x in log if x["caller"] == sites.CALLER} >= {"plant_status", "production_summary", "anomalies",
                                                                        "fouling_forecast", "permit_check"}


def test_site_c_carries_no_numbers_and_b_is_labelled_simulated():
    o = sites.overview()
    by = {s["id"]: s for s in o["sites"]}
    c = by["C"]
    assert c["kpis"] is None and not c["available"] and len(c["needs"]) >= 4
    assert not re.search(r"\d", json.dumps(c, ensure_ascii=False))     # not one digit on the card
    assert by["B"]["data"] == "demo" and "מדומה" in by["B"]["data_he"] and "בדיוני" in by["B"]["name"]
    assert by["A"]["data"] == "demo" and by["A"]["kpis"] == sites.site_a()["kpis"]
    assert "סינתטיים" in by["A"]["data_he"]                             # the fixture built the historian offline
    assert {r["status"] for r in o["infrastructure"]} == {"live", "demo", "planned"}
    assert all(r["status"] == "planned" for r in o["infrastructure"] if r["site"] == "C")
    assert [r["a"] for r in o["compare"]] == [by["A"]["kpis"][r["key"]] for r in o["compare"]]
    assert [r["b"] for r in o["compare"]] == [by["B"]["kpis"][r["key"]] for r in o["compare"]]
    perm = next(r for r in o["compare"] if r["key"] == "permit_pct")
    assert perm["a_stat"] != perm["b_stat"] and perm["a_status"] in ("ok", "warning", "breach") and perm["b_status"] == "near"


def test_without_a_historian_the_screen_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "historian.db")      # does not exist
    o = sites.overview()
    a = next(s for s in o["sites"] if s["id"] == "A")
    assert not a["available"] and a["error"] == sites.NO_HISTORIAN
    assert not re.search(r"[A-Za-z]:\\|/|historian\.db|Run:", a["error"])  # a short Hebrew sentence, no path
    b = next(s for s in o["sites"] if s["id"] == "B")
    assert b["available"] and b["clock_note"] == sites.CLOCK_FALLBACK_HE and o["clock_note"] == sites.CLOCK_FALLBACK_HE
    d = sites.wwtp_detail()
    assert not d["clock_from_historian"] and d["clock_note"] and d["clock"] is None and len(d["series"]) == 14 * 24


# ---------------------------------------------------------------- roles, approvals, audit
def test_roles_approval_request_and_duplicate(monkeypatch):
    from fastapi.testclient import TestClient
    from plant_copilot import web

    monkeypatch.setenv("PLANT_TICKER", "0")
    monkeypatch.setenv("PLANT_OPCUA", "0")
    monkeypatch.setattr(web, "build_history",
                        lambda offline=False: build_history(path=config.DATA_DIR / "web_sites.db", offline=True, end=END))
    with TestClient(web.app) as cl:
        def login(user, pin):
            return {"Authorization": "Bearer " + cl.post("/api/login", json={"user": user, "pin": pin}).json()["token"]}

        noa, dana, yossi = login("noa", "4444"), login("dana", "1111"), login("yossi", "3333")
        assert cl.get("/api/sites").status_code == 401
        o = cl.get("/api/sites", headers=noa)
        assert o.status_code == 200 and o.json()["can_propose"] is False and len(o.json()["sites"]) == 3
        w = cl.get("/api/sites/wwtp", headers=noa).json()
        assert w["simulated"] and len(w["series"]) == 14 * 24 and w["recommendation"]["ref"] == sites.PROPOSAL_REF
        assert w["rain_events"] and all("rain_m3h" in r for r in w["series"])
        assert cl.post("/api/sites/wwtp/propose", headers=noa).status_code == 403          # a viewer reads only
        before = len(approvals.queue()["pending"])
        r = cl.post("/api/sites/wwtp/propose", headers=dana)
        assert r.status_code == 200
        item = r.json()
        assert item["id"].startswith("ap-") and item["status"] == "PENDING" and not item.get("duplicate")
        assert "לא שולח" in item["action"] and len(item["evidence"]) == 6
        assert len(approvals.queue()["pending"]) == before + 1
        again = cl.post("/api/sites/wwtp/propose", headers=yossi).json()                    # same subject, still open
        assert again["duplicate"] and again["id"] == item["id"] and len(approvals.queue()["pending"]) == before + 1
        row = next(x for x in approvals.queue()["pending"] if x["id"] == item["id"])
        assert row["kind"] == "setpoint" and row["proposed_by"] == "דנה לוי"
        with pytest.raises(PermissionError):                                               # the proposer cannot approve
            approvals.decide(item["id"], "approve", "דנה לוי")
        # rejected: the screen may offer the change again, as a new request, this time proposed by an engineer
        assert cl.post(f"/api/approvals/{item['id']}/decide", headers=yossi, json={"verdict": "reject", "note": ""}).json()["status"] == "REJECTED"
        mine = cl.post("/api/sites/wwtp/propose", headers=yossi).json()
        assert mine["id"] != item["id"] and not mine.get("duplicate")
        # an engineer who proposed cannot decide his own request over HTTP either
        own = cl.post(f"/api/approvals/{mine['id']}/decide", headers=yossi, json={"verdict": "approve", "note": ""})
        assert own.status_code == 409
        # another engineer approves it; the screen then shows the approval and refuses the identical change again
        eng2 = login("eiliya", "2222")
        assert cl.post(f"/api/approvals/{mine['id']}/decide", headers=eng2, json={"verdict": "approve", "note": ""}).json()["status"] == "APPROVED"
        w = cl.get("/api/sites/wwtp", headers=dana).json()
        assert w["proposal"]["id"] == mine["id"] and w["proposal"]["status"] == "APPROVED" and w["proposal_block"]
        refused = cl.post("/api/sites/wwtp/propose", headers=dana)
        assert refused.status_code == 409 and mine["id"] in refused.json()["detail"]
    log = [json.loads(x) for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines()]
    props = [x for x in log if x["tool"] == "sites_setpoint_proposal"]
    assert len(props) == 3 and [p["args"]["duplicate"] for p in props] == [False, True, False]
