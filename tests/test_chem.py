"""Chemicals, lab and membranes: lab samples derived from the plant, dosing arithmetic, dose rules,
the replacement outlook that declines when it must, roles and the approval request."""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta

import pytest

from plant_copilot import chem, config, simulator
from plant_copilot.historian import open_ro
from plant_copilot.simulator import build_history

END = datetime(2026, 11, 30, 12)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{2,4}")


@pytest.fixture(scope="module", autouse=True)
def historian(tmp_path_factory):
    saved = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("chem")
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


def _start(con) -> datetime:
    return datetime.fromisoformat(con.execute("SELECT MIN(ts) FROM readings").fetchone()[0])


# ---------------------------------------------------------------- lab
def test_lab_samples_are_a_pure_function_of_the_history_and_the_seed(con):
    a1, a2 = chem.lab_samples(con, "A"), chem.lab_samples(con, "A")
    assert a1 == a2 and len(a1) == 90                                   # one grab sample a day, same every time
    assert chem.lab_samples(con, "A", seed=12) != a1                    # the seed is the only other input
    assert all(s["ts"][11:13] == "09" for s in a1)
    ok = [s for s in a1 if "sdi15" in s]
    for s in ok:  # derived from the reading of the same hour, not invented beside it
        r = con.execute("SELECT perm_cond_1, perm_cond_2 FROM readings WHERE train='A' AND ts=?", (s["ts"],)).fetchone()
        assert (s["sensor_1"], s["sensor_2"]) == (r[0], r[1]) and abs(s["perm_cond_lab"] / r[0] - 1) < 0.1
    for s in a1:  # a train in CIP at 09:00 gives no sample, and says why
        st = con.execute("SELECT status FROM readings WHERE train='A' AND ts=?", (s["ts"],)).fetchone()[0]
        assert ("skipped" in s) == (st == "CIP")


def test_sdi_and_lab_turbidity_rise_with_the_planted_intake_event(con):
    ev0 = _start(con) + timedelta(days=simulator.INTAKE_EVENT_DAY)
    ev1 = ev0 + timedelta(days=0.3)
    for t in ("A", "B"):
        ok = [s for s in chem.lab_samples(con, t) if "sdi15" in s]
        # a sample sees the event if its 24 hours of filter load overlap the event hours
        inside = [s for s in ok if ev0 < datetime.fromisoformat(s["ts"]) <= ev1 + timedelta(hours=24)]
        outside = [s for s in ok if s not in inside]
        assert inside and len(outside) > 60
        assert min(s["sdi15"] for s in inside) > max(s["sdi15"] for s in outside)
        assert min(s["feed_turb_lab"] for s in inside) > max(s["feed_turb_lab"] for s in outside)
        lim = chem.limits()["parameters"]
        assert all("sdi15" in s["over"] for s in inside) and not any("sdi15" in s["over"] for s in outside)
        assert 1.5 < min(s["sdi15"] for s in outside) and max(s["sdi15"] for s in outside) < lim["sdi15"]["max"]


def test_lab_names_the_sensor_the_simulator_drifts(con):
    # simulator.py: the planted drift adds st.drift_us to perm_cond_2 of train B from DRIFT_DAY
    assert simulator.DRIFT_DAY < 90
    v = chem.lab_view(con, days=30)
    fb, fa = v["trains"]["B"]["finding"], v["trains"]["A"]["finding"]
    assert fb["kind"] == "lab_sensor_drift" and fb["drifted"] == "2" and fb["detector_saw_disagreement"]
    assert abs(fb["gap_pct"]["1"]) < 4 < fb["gap_pct"]["2"]
    assert "חיישן 2" in fb["title"] and "חיישן 1" in fb["suggested_action"] and "µS/cm" in fb["evidence"]
    assert fb["since"] >= (_start(con) + timedelta(days=simulator.DRIFT_DAY)).date().isoformat()
    assert fa["kind"] == "lab_agrees" and not fa["detector_saw_disagreement"]
    # before the drift began, the lab sits with both sensors of B
    early = [s for s in chem.lab_samples(con, "B") if "sdi15" in s and
             datetime.fromisoformat(s["ts"]) < _start(con) + timedelta(days=simulator.DRIFT_DAY)]
    assert chem.sensor_finding(early, "B")["kind"] == "lab_agrees"


def test_ranges_are_plausible_for_swro(con):
    for t in ("A", "B"):
        ok = [s for s in chem.lab_samples(con, t) if "sdi15" in s]
        assert all(150 < s["perm_cond_lab"] < 450 for s in ok)            # µS/cm, first-pass permeate
        assert all(0.4 < s["boron_perm"] < 1.2 for s in ok)                # mg/L
        assert all(0.05 <= s["cl2_sbs_point"] <= 1.0 for s in ok)          # mg/L before SBS
        assert all(s["cl2_membrane"] < 0.02 for s in ok)                   # below detection with the plant's SBS


# ---------------------------------------------------------------- chemicals
def test_chemical_kg_and_cost_are_arithmetic_over_the_plant_flows(con):
    d = chem.dosing(con, days=30)
    cfg = chem.setpoints()
    q = con.execute("SELECT SUM(feed_flow), SUM(perm_flow) FROM readings WHERE status='RUN' AND ts>? AND feed_flow>0",
                    (d["since"],)).fetchone()
    assert d["perm_m3"] == round(q[1]) and d["feed_m3"] == round(q[0])
    assert d["covered_hours"] == 30 * 24                                   # (since, end]: 720 hours, not 721
    cost = 0.0
    for c in d["chemicals"]:
        sp, price = cfg["chemicals"][c["id"]]["setpoint_mg_l"], cfg["chemicals"][c["id"]]["price_ils_kg"]
        kg = sp * q[0] / 1000                                              # mg/L x m3 = g; / 1000 = kg
        assert c["actual_kg"] == round(kg, 1) and c["actual_kg_day"] == round(kg / 30, 1)
        assert c["actual_ils_month"] == round(kg * price)
        # the saving shown is the change that is proposed: a fixed setpoint, or the hour-by-hour curve
        prop = c["proposed_mg_l"] * q[0] / 1000 if c["mode"] == "fixed" else c["recommended_kg"]
        assert abs(c["diff_kg_month"] - (kg - prop)) <= 1 and abs(c["diff_ils_month"] - (kg - prop) * price) <= 1 + price
        cost += kg * price
    n_cip = con.execute("SELECT COUNT(*) FROM events WHERE type='CIP' AND ts>?", (d["since"],)).fetchone()[0]
    per_clean = sum(p["kg"] * p["price_ils_kg"] for p in cfg["cip"]["per_clean_per_train"])
    assert d["cip"]["cleans"] == n_cip and d["cip"]["ils"] == round(n_cip * per_clean)
    assert per_clean == pytest.approx(6000, abs=50)                       # the example in data/permit.json
    assert d["ils_per_m3"] == round((cost + n_cip * per_clean) / q[1], 4)
    assert 0.03 < d["ils_per_m3"] < 0.3                                    # ₪/m3, plausible for SWRO chemicals


def test_sbs_fixed_setpoint_covers_the_highest_chlorine_and_the_saving_is_that_change(con):
    d = chem.dosing(con, days=30)
    sbs = next(c for c in d["chemicals"] if c["id"] == "sbs")
    rule = chem.setpoints()["chemicals"]["sbs"]["rule"]
    # every lab chlorine that applied to an hour of the window: samples in the window, and the one just before it
    used = []
    for t in ("A", "B"):
        ss = [s for s in chem.lab_samples(con, t) if "cl2_sbs_point" in s]
        inside = [s for s in ss if s["ts"] > d["since"]]
        before = [s for s in ss if s["ts"] <= d["since"]][-1:]
        used += [s["cl2_sbs_point"] for s in before + inside]
    worst = chem.sbs_dose(rule, max(used))
    assert sbs["mode"] == "fixed" and sbs["proposed_mg_l"] >= worst - 1e-9            # never below the rule's worst hour
    assert sbs["proposed_mg_l"] - worst < 0.05 and sbs["basis_cl2"]["mg_l"] == max(used)
    assert sbs["direction"] == "reduce" and sbs["diff_ils_month"] > 0
    p = chem.proposal(con, "sbs")
    q = con.execute("SELECT SUM(feed_flow) FROM readings WHERE status='RUN' AND ts>? AND feed_flow>0", (d["since"],)).fetchone()[0]
    saving_kg = (sbs["setpoint_mg_l"] - p["to_mg_l"]) * q / 1000
    assert p["to_mg_l"] == sbs["proposed_mg_l"] and abs(p["diff_kg_month"] - saving_kg) <= 1
    assert abs(p["diff_ils_month"] - saving_kg * sbs["price_ils_kg"]) <= sbs["price_ils_kg"] + 1
    assert any(f"{p['diff_ils_month']:,}" in x for x in p["evidence"])               # the request shows the same number
    assert d["largest_saving"]["ils_month"] == max(c["diff_ils_month"] for c in d["chemicals"] if c["direction"] == "reduce")
    assert d["largest_saving"]["id"] == max((c for c in d["chemicals"] if c["direction"] == "reduce"),
                                            key=lambda c: c["diff_ils_month"])["id"]
    co = next(c for c in d["chemicals"] if c["id"] == "coagulant")
    assert co["hours_under_dosed"] > 0 and co["recommended_max_mg_l"] > co["setpoint_mg_l"]  # the event asked for more


def test_dose_rules_at_their_boundaries():
    curve = [[0.5, 0.8], [1.0, 1.1], [2.0, 1.8], [5.0, 3.5], [8.0, 4.5]]
    assert chem.curve_dose(curve, 0.0) == 0.8 and chem.curve_dose(curve, 0.5) == 0.8      # clamped below
    assert chem.curve_dose(curve, 8.0) == 4.5 and chem.curve_dose(curve, 50.0) == 4.5     # clamped above
    assert chem.curve_dose(curve, 2.0) == pytest.approx(1.8) and chem.curve_dose(curve, 1.5) == pytest.approx(1.45)
    sbs = {"stoich_mg_per_mg_cl2": 1.47, "safety_factor": 2.0, "min_mg_l": 1.0}
    assert chem.sbs_dose(sbs, 0.0) == 1.0                                  # the floor
    edge = 1.0 / (1.47 * 2.0)
    assert chem.sbs_dose(sbs, edge) == pytest.approx(1.0)                  # rule and floor meet
    assert chem.sbs_dose(sbs, 0.5) == pytest.approx(1.47) and chem.sbs_dose(sbs, edge - 0.01) == 1.0
    anti = {"ref_dose_mg_l": 1.0, "ref_recovery": 0.45, "min_mg_l": 0.6}
    assert chem.antiscalant_dose(anti, 0.45) == pytest.approx(1.0)
    assert chem.antiscalant_dose(anti, 0.50) == pytest.approx(1.1)        # 0.55 / 0.50
    assert chem.antiscalant_dose(anti, 0.05) == 0.6                        # the floor


def test_hold_band_gives_no_proposal(con):
    d = chem.dosing(con, days=30)
    anti = next(c for c in d["chemicals"] if c["id"] == "antiscalant")
    assert anti["direction"] == "hold"                                     # within 5% of the setpoint
    with pytest.raises(ValueError):
        chem.proposal(con, "antiscalant")
    with pytest.raises(KeyError):
        chem.proposal(con, "chlorine")


# ---------------------------------------------------------------- membranes
def test_no_replacement_date_when_the_trend_is_not_significant(con):
    import random

    g = random.Random(3)
    xs = list(range(90))
    flat = [99.53 + 0.02 * ((x % 30) < 15) + g.gauss(0, 0.01) for x in xs]   # saw-tooth and noise, no decline
    f = chem.trend_fit(xs, flat, 99.40)
    assert f["status"] == "not_significant" and "years_low" not in f and not DATE.search(f["statement"])
    falling = [99.60 - 0.0015 * x + g.gauss(0, 0.003) for x in xs]
    r = chem.trend_fit(xs, falling, 99.40)
    assert r["status"] == "range" and 0 < r["years_low"] <= r["years_high"] and not DATE.search(r["statement"])
    assert "חודשים" in r["statement"] and "לא תאריך" in r["statement"]          # near: months, not a day
    slow = [99.60 - 0.0002 * x + g.gauss(0, 0.002) for x in xs]
    s = chem.trend_fit(xs, slow, 99.40)
    assert s["status"] == "range" and s["years_high"] > 2 and "שנים" in s["statement"] and not DATE.search(s["statement"])
    assert s["years_low"] < s["years_high"] and s["range_text"] == "2 עד 3 שנים"   # a range, rounded outward
    for seed, sl, life in ((7, 0.0002, None), (0, 0.00012, 5)):
        # just significant: the far end runs away (ratio > 3) or past the assumed membrane life: no range is printed
        gg = random.Random(seed)
        if life:
            weak = [99.60 - sl * x + 0.004 * ((x % 20) < 10) + gg.gauss(0, 0.002) for x in xs]
        else:
            weak = [99.45 - sl * x + 0.01 * ((x % 20) < 10) + gg.gauss(0, 0.004) for x in xs]
        u = chem.trend_fit(xs, weak, 99.40, max_years=life)
        assert u["status"] == "undetermined" and "לא ניתן לקבוע" in u["statement"] and "range_text" not in u
        assert (u["years_high"] > 3 * u["years_low"]) if not life else u["years_high"] > life
    assert r["years_high"] <= 3 * r["years_low"] and s["years_high"] <= 3 * s["years_low"]
    assert chem.trend_fit(xs[:10], falling[:10], 99.40)["status"] == "not_enough_data"
    assert chem.trend_fit(xs, [99.3] * 90, 99.40)["status"] == "below_threshold"
    m = chem.membranes(con)
    for t in ("A", "B"):
        o = m["trains"][t]["outlook"]
        assert o["status"] in ("not_significant", "range", "undetermined", "not_enough_data", "below_threshold")
        assert not DATE.search(o["statement"])
        if o["status"] not in ("range", "undetermined"):
            assert "years_low" not in o
        if o["status"] != "range":
            assert "range_text" not in o


def test_cleanings_recover_flow_and_provision_is_arithmetic(con):
    m = chem.membranes(con)
    n = con.execute("SELECT COUNT(*) FROM events WHERE type='CIP'").fetchone()[0]
    assert sum(v["cleanings_count"] for v in m["trains"].values()) == n
    done = [c for v in m["trains"].values() for c in v["cleanings"] if c["status"] == "ok"]
    assert done and all(5 < c["npf_recovered_pct"] < 20 and c["nsr_after"] > c["nsr_before"] for c in done)
    p, cfg = m["provision"], chem.setpoints()["membranes"]
    assert p["fleet_ils"] == 2 * cfg["elements_per_train"] * cfg["price_ils_per_element"]
    assert p["ils_per_m3"] == round(p["fleet_ils"] / cfg["assumed_life_years"] / p["m3_per_year"], 4)
    assert all(99.0 < v["nsr_now"] < 99.9 for v in m["trains"].values())


# ---------------------------------------------------------------- API, roles, approvals
def test_api_roles_and_the_dosing_request(monkeypatch):
    from fastapi.testclient import TestClient

    from plant_copilot import web

    monkeypatch.setenv("PLANT_TICKER", "0")
    monkeypatch.setenv("PLANT_OPCUA", "0")
    monkeypatch.setattr(web, "build_history",
                        lambda offline=False: build_history(path=config.DATA_DIR / "web_chem.db", offline=True, end=END))
    with TestClient(web.app) as c:
        h = lambda u, pin: {"Authorization": "Bearer " + c.post("/api/login", json={"user": u, "pin": pin}).json()["token"]}  # noqa: E731
        noa, dana, yossi, eiliya = h("noa", "4444"), h("dana", "1111"), h("yossi", "3333"), h("eiliya", "2222")
        assert c.get("/api/chem").status_code == 401
        v = c.get("/api/chem", headers=noa).json()
        assert not v["can_propose"] and v["kpis"]["lab_samples"] > 0 and v["dosing"]["chemicals"]
        assert c.get("/api/chem?days=200", headers=noa).status_code == 422
        for sub in ("/lab", "/dosing", "/membranes"):
            assert c.get("/api/chem" + sub, headers=noa).status_code == 200
        assert c.post("/api/chem/propose", json={"chemical": "sbs"}, headers=noa).status_code == 403   # a viewer reads only
        assert c.post("/api/chem/propose", json={"chemical": "x"}, headers=dana).status_code == 422
        assert c.post("/api/chem/propose", json={"chemical": "antiscalant"}, headers=dana).status_code == 409  # nothing to change
        r = c.post("/api/chem/propose", json={"chemical": "sbs"}, headers=dana)
        assert r.status_code == 200
        r = r.json()
        assert r["id"].startswith("ap-") and r["status"] == "PENDING" and r["to_mg_l"] < r["from_mg_l"]
        assert "משאבת המינון" in r["action"] and r["risk"] == "גבוה"
        dup = c.post("/api/chem/propose", json={"chemical": "sbs"}, headers=dana).json()
        assert dup.get("duplicate") and dup["id"] == r["id"]                                        # once per chemical
        q = c.get("/api/approvals", headers=yossi).json()
        item = next(x for x in q["pending"] if x["id"] == r["id"])
        assert item["kind"] == "dosing" and item["ref"] == "dosing:sbs" and item["evidence"]
        assert c.get("/api/chem", headers=dana).json()["proposals"]["sbs"]["status"] == "PENDING"
        # the proposer cannot approve: an engineer proposes, the same engineer is refused, another approves
        e = c.post("/api/chem/propose", json={"chemical": "coagulant"}, headers=eiliya).json()
        assert c.post(f"/api/approvals/{e['id']}/decide", json={"verdict": "approve"}, headers=eiliya).status_code == 409
        assert c.post(f"/api/approvals/{e['id']}/decide", json={"verdict": "approve"}, headers=yossi).json()["status"] == "APPROVED"
    audit = [json.loads(x) for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]
    props = [a for a in audit if a["tool"] == "chem_dosing_proposal"]
    assert len(props) == 3 and props[1]["args"]["duplicate"] and props[0]["args"]["item"] == r["id"]
