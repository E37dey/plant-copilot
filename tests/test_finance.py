"""Finance screen: energy priced hour by hour at the official time-of-use rate, a variance split that adds up, a pump
figure that matches a day-by-day sum, a forecast inside its range (and none on a short history), roles and separation
of duties on the report request, resend once the numbers change, and a CSV that a spreadsheet will not execute."""

from __future__ import annotations

import copy
import csv
import io
import json
import random
from datetime import datetime, timedelta

import pytest

from plant_copilot import analytics, approvals, config, finance, tariff, tools
from plant_copilot.historian import open_ro
from plant_copilot.simulator import build_history

END = datetime(2026, 11, 30, 12)
PINS = {"yossi": "3333", "eiliya": "2222", "dana": "1111", "noa": "4444"}
# table 5.2-1, high voltage, read by hand from data/real/il_tou_tariff.json (agorot / 100)
HV = {"winter": {"off_peak": 0.2973, "peak": 0.8577}, "transition": {"off_peak": 0.2903, "peak": 0.3217},
      "summer": {"off_peak": 0.3286, "peak": 1.3313}}


@pytest.fixture(scope="module", autouse=True)
def data_dir(tmp_path_factory):
    old = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("finance")
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = d, d / "historian.db", d / "audit.jsonl"
    sim = build_history(path=config.DB_PATH, offline=True, end=END, seed=7)
    sim.con.close()
    finance._cache.clear()
    yield d
    finance._cache.clear()
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = old


@pytest.fixture(scope="module")
def view():
    return finance.view()


@pytest.fixture(scope="module")
def client(data_dir):
    from fastapi.testclient import TestClient
    from plant_copilot import web

    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("PLANT_TICKER", "0")
        mp.setenv("PLANT_OPCUA", "0")
        mp.setattr(web, "build_history",
                   lambda offline=False: build_history(path=data_dir / "web_finance.db", offline=True, end=END))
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


# ---------------------------------------------------------------- the official tariff, hour by hour
@pytest.mark.parametrize("ts, season, block, day", [
    # winter (December, January, February): peak 17:00-22:00 on every day, Friday and Saturday too
    ("2026-12-01T18:00", "winter", "peak", "weekday"),            # Tuesday
    ("2026-12-01T16:00", "winter", "off_peak", "weekday"),
    ("2026-12-01T22:00", "winter", "off_peak", "weekday"),        # 22:00 is the first hour after the block
    ("2026-12-04T17:00", "winter", "peak", "friday_and_holiday_eve"),
    ("2026-02-14T21:00", "winter", "peak", "saturday_and_holiday"),
    ("2026-02-14T03:00", "winter", "off_peak", "saturday_and_holiday"),
    # transition (March, April, May, October, November): peak 17:00-22:00 on weekdays only
    ("2026-11-03T17:00", "transition", "peak", "weekday"),
    ("2026-03-10T21:00", "transition", "peak", "weekday"),
    ("2026-11-03T22:00", "transition", "off_peak", "weekday"),
    ("2026-11-03T03:00", "transition", "off_peak", "weekday"),
    ("2026-11-06T18:00", "transition", "off_peak", "friday_and_holiday_eve"),
    ("2026-11-07T18:00", "transition", "off_peak", "saturday_and_holiday"),
    ("2026-05-31T18:00", "transition", "peak", "weekday"),        # Sunday is a weekday in Israel
    # summer (June to September): peak 17:00-23:00 on weekdays only
    ("2026-07-07T22:00", "summer", "peak", "weekday"),
    ("2026-07-07T23:00", "summer", "off_peak", "weekday"),
    ("2026-07-12T17:00", "summer", "peak", "weekday"),            # Sunday
    ("2026-09-30T19:00", "summer", "peak", "weekday"),
    ("2026-07-10T18:00", "summer", "off_peak", "friday_and_holiday_eve"),
    ("2026-07-11T20:00", "summer", "off_peak", "saturday_and_holiday"),
    ("2026-06-01T12:00", "summer", "off_peak", "weekday"),
])
def test_rate_of_one_hour_matches_the_table(ts, season, block, day):
    r = tariff.rate_at(datetime.fromisoformat(ts), "hv")
    assert (r["season"], r["block"], r["day_type"]) == (season, block, day)
    assert r["ils_kwh"] == pytest.approx(HV[season][block], abs=1e-9)


def test_hourly_rates_agree_with_the_flat_average():
    """averages() (used by other screens) and rate_at() read the same table: a flat load over the year averages the same."""
    hours = [datetime(2026, 1, 1) + timedelta(hours=i) for i in range(365 * 24)]
    mean = sum(tariff.rate_at(h, "hv")["ils_kwh"] for h in hours) / len(hours)
    assert mean == pytest.approx(tariff.averages("hv")["flat_ils_kwh"], rel=0.005)
    assert tariff.rate_at(datetime(2026, 7, 7, 18), "ehv")["ils_kwh"] == pytest.approx(1.2897)


# ---------------------------------------------------------------- the numbers
def test_month_totals_from_hand_priced_hours():
    """A history of three hours, priced by hand: Saturday 5 December, winter, 16:00 off-peak, 17:00 and 18:00 peak."""
    pt = lambda h, v: {"t": f"2026-12-05T{h}", "v": v}  # noqa: E731
    inp = {"end": "2026-12-05T18:00", "first": "2026-12-05T16:00", "days": 90, "cips": [], "anomalies": {"findings": []},
           "pump_ratio": {}, "historian": {"from": "2026-12-05T16:00", "kwh_all": 1060, "kwh_run": 1060, "m3_run": 350},
           "trains": {"A": {"production_m3": [pt(16, 100), pt(17, 100), pt(18, 100)], "sec_kwh_m3": [pt(16, 3.0), pt(17, 3.0), pt(18, 3.0)]},
                      "B": {"production_m3": [pt(17, 50)], "sec_kwh_m3": [pt(17, 3.2)]}}}
    v = finance.compute(inp)
    dec = next(p for p in v["periods"] if p["key"] == "2026-12")
    e = dec["energy"]
    actual = 300 * 0.2973 + 300 * 0.8577 + 160 * 0.8577 + 300 * 0.8577
    plan_kwh_h = 8326 / 24 * 2.8
    budget = plan_kwh_h * 0.99 * (0.2973 + 0.8577 + 0.8577)
    assert e["exact"]["actual"] == pytest.approx(actual, abs=1e-9) and e["actual"] == round(actual) == 741
    assert e["exact"]["budget"] == pytest.approx(budget, abs=1e-9)
    assert e["kwh"] == 1060 and e["v_actual"] == 350
    assert e["exact"]["price"] == pytest.approx(actual * 0.01, abs=1e-9)  # the budget's -1% assumption, nothing else
    assert e["volume"] + e["efficiency"] + e["price"] == e["variance"]
    assert v["periods"][0]["energy"]["actual"] == e["actual"]
    # a short history: no forecast, no range, and the screen says why
    assert v["forecast"] is None and "3" in v["forecast_reason"] and "אין תחזית" in v["forecast_reason"]
    assert v["window"]["before"] == "01.01 עד 05.12 בשעה 15:00"
    assert v["reconciliation"]["computed_kwh"] == 1060 and v["reconciliation"]["kwh_diff_pct"] == 0
    r = finance.report(v)
    assert v["forecast_reason"] in r["text"] and "תחזית לתקופה" not in r["text"]


def test_energy_actual_is_every_running_hour_at_its_own_rate(view):
    """Recomputed here from the same tool outputs: kpi_trend hourly production and specific energy, per train,
    each hour at the official rate of that hour."""
    cost: dict[str, float] = {}
    m3: dict[str, float] = {}
    for t in ("A", "B"):
        prod = tools.call("kpi_trend", {"metric": "production_m3", "train": t, "days": 90, "bucket": "hour"}, caller="test")["points"]
        sec = {p["t"]: p["v"] for p in tools.call("kpi_trend", {"metric": "sec_kwh_m3", "train": t, "days": 90, "bucket": "hour"},
                                                 caller="test")["points"]}
        for p in prod:
            r = tariff.rate_at(datetime.fromisoformat(p["t"] + ":00"), "hv")["ils_kwh"]
            cost[p["t"][:7]] = cost.get(p["t"][:7], 0.0) + p["v"] * sec[p["t"]] * r
            m3[p["t"][:7]] = m3.get(p["t"][:7], 0.0) + p["v"]
    months = [p for p in view["periods"] if p["key"] != "all"]
    assert [p["key"] for p in months] == ["2026-09", "2026-10", "2026-11"]
    for p in months:
        e = p["energy"]
        assert e["exact"]["actual"] == pytest.approx(cost[p["key"]], rel=1e-12)
        assert e["actual"] == round(cost[p["key"]])
        assert e["v_actual"] == round(m3[p["key"]])
        assert p["lines"][0]["key"] == "energy" and p["lines"][0]["actual"] == e["actual"] and p["lines"][0]["source"] == "computed"
    by = {p["key"]: p["energy"] for p in months}
    # summer peak hours make September dear, October and November are transition months
    assert by["2026-09"]["rate_actual"] > 0.45 and 0.28 < by["2026-10"]["rate_actual"] < 0.31
    assert by["2026-11"]["seasons_he"] == ["מעבר"]
    whole = view["periods"][0]["energy"]
    assert whole["exact"]["actual"] == pytest.approx(sum(cost.values()), rel=1e-12)


def test_budget_is_seasonal_and_says_its_assumption(view):
    """Budget rate of a month = the table rate of its hours for a flat load, less the budget's stated 1% (an example)."""
    oct_ = next(p for p in view["periods"] if p["key"] == "2026-10")["energy"]
    hours = [datetime(2026, 10, 1) + timedelta(hours=i) for i in range(31 * 24)]
    flat = sum(tariff.rate_at(h, "hv")["ils_kwh"] for h in hours) / len(hours)
    assert oct_["rate_budget"] == pytest.approx(flat * 0.99, abs=1e-4)
    sep = next(p for p in view["periods"] if p["key"] == "2026-09")["energy"]
    assert sep["rate_budget"] > oct_["rate_budget"] * 1.5
    budget = json.loads(finance.BUDGET_PATH.read_text(encoding="utf-8"))["energy"]
    assert budget["budget_rate_vs_table_pct"] == -1 and "לדוגמה" in budget["basis"]
    assert "2 קווים × 177 m³ לשעה × 24 שעות × זמינות 98% = 8,326" in budget["basis"]
    assert round(2 * 177 * 24 * 0.98) == budget["plan_m3_per_day"]
    tf = view["tariff"]
    # the headline driver is an effect computed from the plant, not the synthetic tariff assumption
    assert view["driver"]["key"] in ("energy_volume", "energy_efficiency")
    assert tf["budget_adj_pct"] == -1 and "בלי רכיב הקיבולת" in tf["how"] and "מע\"מ" in tf["how"] and "חגים" in tf["how"]


def test_energy_variance_split_adds_up_exactly(view):
    for p in view["periods"]:
        x = p["energy"]["exact"]
        assert x["volume"] + x["efficiency"] + x["price"] == pytest.approx(x["variance"], abs=1e-6)
        assert x["actual"] - x["budget"] == pytest.approx(x["variance"], abs=1e-9)
        e = p["energy"]  # whole shekels on screen still add up
        assert e["volume"] + e["efficiency"] + e["price"] == e["variance"] == e["actual"] - e["budget"]
        assert abs(e["price"] - x["price"]) <= 3


def test_split_adds_up_for_any_hours():
    rnd = random.Random(3)
    for _ in range(200):
        rows = [(rnd.uniform(0, 400), rnd.uniform(0, 1300), r, r * rnd.uniform(.9, 1.1))
                for r in (rnd.choice([0.29, 0.32, 0.86, 1.33]) for _ in range(rnd.randint(1, 60)))]
        d = finance.decompose(rows, rnd.uniform(100, 400), rnd.uniform(2, 4))
        assert d["volume"] + d["efficiency"] + d["price"] == pytest.approx(d["actual"] - d["budget"], rel=1e-9, abs=1e-6)
    d = finance.decompose([(350, 350 * 2.8, 0.3, 0.3)] * 5, 350, 2.8)
    assert d["volume"] == d["efficiency"] == d["price"] == 0


def test_lines_add_up_to_the_total_and_sources_are_labelled(view):
    for p in view["periods"]:
        assert sum(ln["budget"] for ln in p["lines"]) == p["total"]["budget"]
        assert sum(ln["actual"] for ln in p["lines"]) == p["total"]["actual"]
        assert p["total"]["variance"] == p["total"]["actual"] - p["total"]["budget"]
        src = {ln["key"]: ln["source"] for ln in p["lines"]}
        assert src == {"energy": "computed", "membranes": "mixed", "chemicals": "synthetic", "maintenance": "synthetic",
                       "labour": "synthetic", "other": "synthetic"}
    for path in (finance.BUDGET_PATH, finance.ACTUALS_PATH):
        assert "סינתטי" in json.loads(path.read_text(encoding="utf-8"))["_note"]


def test_membranes_count_cleanings_from_the_event_log(view):
    cips = tools.call("plant_events", {"kind": "CIP", "days": 90}, caller="test")
    nov = next(p for p in view["periods"] if p["key"] == "2026-11")
    mem = next(ln for ln in nov["lines"] if ln["key"] == "membranes")
    assert mem["cip"] == sum(c["ts"].startswith("2026-11") for c in cips)


def test_window_and_reconciliation_are_the_analysed_window(view):
    w = view["window"]
    assert w["from"] == "2026-09-01T12:00" and w["to"] == "2026-11-30T12:00"
    assert w["before"] == "01.01 עד 01.09 בשעה 11:00"
    sep = next(p for p in view["periods"] if p["key"] == "2026-09")
    assert sep["partial"] and sep["days"] == pytest.approx(29.5, abs=0.05)
    assert view["report_period"] == "2026-11"
    rc = view["reconciliation"]
    assert rc["from"] == w["from"] and rc["to"] == w["to"]
    con = open_ro()
    try:
        m3, kwh = con.execute("SELECT SUM(perm_flow), SUM(power_kw) FROM readings WHERE status='RUN' AND ts>=? AND ts<=?",
                              (w["from"], w["to"])).fetchone()
    finally:
        con.close()
    assert rc["computed_m3"] == round(m3) and rc["m3_diff"] == 0
    assert abs(rc["computed_kwh"] - kwh) / kwh < 1e-4 and rc["cip_kwh"] >= 0


def test_window_at_the_start_of_a_year(tmp_path):
    """On 3 January the window is 1 January to now: 2.5 days, nothing before it, no forecast, reconciliation on those days."""
    old = (config.DATA_DIR, config.DB_PATH)
    config.DATA_DIR, config.DB_PATH = tmp_path, tmp_path / "historian.db"
    try:
        sim = build_history(path=config.DB_PATH, offline=True, end=datetime(2027, 1, 3, 12), seed=7)
        sim.con.close()
        v = finance.compute(finance.plant_inputs())
        assert v["window"]["from"] == "2027-01-01T00:00" and v["window"]["days"] == 2.5 and v["window"]["before"] is None
        assert [p["key"] for p in v["periods"]] == ["all", "2027-01"] and v["report_period"] == "2027-01"
        assert v["forecast"] is None and "אין אף שבוע מלא" in v["forecast_reason"]
        assert all(c["forecast"] is None for c in v["cumulative"])
        rc = v["reconciliation"]
        assert rc["from"] == "2027-01-01T00:00" and rc["days"] == 2.5 and rc["m3_diff"] == 0
        con = open_ro()
        try:
            kwh = con.execute("SELECT SUM(power_kw) FROM readings WHERE status='RUN' AND ts>='2027-01-01T00:00'").fetchone()[0]
        finally:
            con.close()
        assert abs(rc["computed_kwh"] - kwh) / kwh < 1e-4
        assert v["periods"][1]["energy"]["seasons_he"] == ["חורף"]
    finally:
        config.DATA_DIR, config.DB_PATH = old
        finance._cache.clear()


def test_forecast_is_between_its_low_and_high_and_starts_at_the_window(view):
    f = view["forecast"]
    assert f["remaining_days"] == pytest.approx(31.5, abs=0.05) and f["weeks"] >= finance.MIN_FORECAST_WEEKS
    assert f["from"] == view["window"]["from"] and f["from_label"] == "01.09"
    assert "01.09.2026" in f["assumptions"][0] and "לא ב-1 בינואר" in f["assumptions"][0]
    rr = f["run_rate"]
    assert rr["kwh_day_low"] <= rr["kwh_day"] <= rr["kwh_day_high"] and rr["other_day_low"] <= rr["other_day"] <= rr["other_day_high"]
    for k in ("total", "energy"):
        x = f[k]
        assert x["low"] <= x["point"] <= x["high"] and x["point"] >= x["actual"]
    assert f["total"]["actual"] == view["periods"][0]["total"]["actual"]
    # the rest of 30 November is transition, December is winter: 5 peak hours every day at 0.8577, the rest at 0.2973
    assert f["seasons_remaining"] == ["חורף", "מעבר"]
    dec = (5 * 0.8577 + 19 * 0.2973) / 24
    assert f["rate_remaining"] == pytest.approx((31 * 24 * dec + 6 * 0.2903 + 5 * 0.3217) / (31 * 24 + 11), abs=1e-4)
    # the chart's cumulative lines end at the same numbers as the tiles
    last = view["cumulative"][-1]
    assert last["forecast"] == f["total"]["point"] and last["budget"] == f["total"]["budget"]


def test_pump_figure_is_the_day_by_day_sum(view):
    """The pump's extra energy in November: each running hour of its train x (ratio - 1) / ratio, the day's ratio to the
    pump model, from the finding's start date. Not the latest excess times every day."""
    nov = next(p for p in view["periods"] if p["key"] == "2026-11")
    an = tools.call("anomalies", {"days": 30}, caller="test")
    pump = next((f for f in an["findings"] if f["kind"] == "pump_efficiency"), None)
    assert pump, "the simulated plant has a planted pump fault"
    pu = nov["pump"]
    assert pu["train"] == pump["train"] and pu["since"] == pump["since"]
    con = open_ro()
    try:
        ratio = dict(analytics._rolling_ratio(con, pump["train"], view["window"]["from"]))
        kwh = ils = 0.0
        for ts, p in con.execute("SELECT ts, power_kw FROM readings WHERE train=? AND status='RUN' AND ts>=? AND ts<=?",
                                 (pump["train"], pump["since"] + "T00:00", view["window"]["to"])):
            ex = p * (ratio[ts[:10]] - 1) / ratio[ts[:10]]
            kwh += ex
            ils += ex * tariff.rate_at(datetime.fromisoformat(ts), "hv")["ils_kwh"]
    finally:
        con.close()
    assert abs(pu["kwh"] - kwh) <= 2 and abs(pu["ils"] - ils) <= 2
    # the old way (latest excess per day x every day) would be about half again as much
    naive = pump["cost_estimate"]["extra_kwh_per_day"] * ((END - datetime.fromisoformat(pump["since"])).total_seconds() / 86400)
    assert pu["kwh"] < 0.85 * naive
    assert pu["pct_now"] == pytest.approx(6, abs=1.5) and nov["energy"]["efficiency"] > 0
    assert 0 < pu["share_of_efficiency_pct"] < 100


def test_report_draft_is_built_from_the_numbers_and_tells_the_same_story(view):
    r = view["report"]
    nov = next(p for p in view["periods"] if p["key"] == "2026-11")
    t, e = nov["total"], nov["energy"]
    assert r["ref"] == "finance:2026-11@2026-11-30T12:00" and r["period_he"] == "נובמבר 2026 (עד 30.11)"
    assert r["title"] == "דוח עלויות תפעול: נובמבר 2026 (עד 30.11)"
    assert f"₪{t['actual']:,}" in r["text"] and f"₪{e['actual']:,}" in r["text"]
    assert ("מעל התקציב" if t["variance"] > 0 else "מתחת לתקציב") in r["sentences"][0]
    lead = max(("volume", "efficiency", "price"), key=lambda k: abs(e[k]))
    assert f"הרכיב הגדול: {finance.EFFECT_HE[lead]}" in r["text"]
    assert f"כ-{nov['pump']['kwh']:,} kWh" in r["text"] and "בעלייה עד" in r["text"]
    assert "חיסכון" not in r["text"].replace("לא חיסכון", "")
    assert "—" not in r["text"] and "–" not in r["text"]
    assert "בלי קיבולת ובלי מע\"מ" in r["text"]


def test_lower_production_is_not_called_a_saving():
    assert finance._effect("volume", -1200) == "כמות -₪1,200 (פחות ייצור, לא חיסכון)"
    assert finance._effect("volume", 1200) == "כמות +₪1,200" and finance._effect("efficiency", -5) == "נצילות -₪5"


# ---------------------------------------------------------------- CSV
def test_csv_cells_that_look_like_formulas_are_quoted():
    c = finance.csv_cell
    for bad in ("=HYPERLINK(\"http://x\")", "+1+1", "-2+3", "@SUM(A1)", "\tcmd", "\r=1"):
        assert c(bad).startswith("'"), bad
    assert c("כימיקלים") == "כימיקלים" and c("-1234") == "-1234" and c("-12.5") == "-12.5"
    assert c(-1234) == "-1234" and c(None) == "" and c(5.5) == "5.5"


def test_variance_csv_escapes_a_hostile_line_name(view):
    budget = json.loads(finance.BUDGET_PATH.read_text(encoding="utf-8"))
    budget["lines"][0]["name"] = "=cmd|' /C calc'!A0"
    budget["lines"][0]["what"] = "@evil"
    v = finance.compute(finance.plant_inputs(), budget=budget)
    out = finance.variance_csv(v, "all")
    assert out.startswith("﻿")
    rows = list(csv.reader(io.StringIO(out.lstrip("﻿"))))
    assert rows[0][3] == "סעיף" and len(rows) == 1 + 6 + 1
    names = [r[3] for r in rows[1:]]
    assert "'=cmd|' /C calc'!A0" in names
    for r in rows[1:]:
        for cell in r:
            assert not cell.startswith(("=", "+", "@")) and not (cell.startswith("-") and not cell.lstrip("-").replace(".", "").isdigit())
    with pytest.raises(LookupError):
        finance.variance_csv(v, "1999-01")
    assert len(list(csv.reader(io.StringIO(finance.variance_csv(v, "every").lstrip("﻿"))))) == 1 + 4 * 7


# ---------------------------------------------------------------- API: roles, one request, separation of duties, audit
def test_reading_needs_a_signed_in_user(client, auth):
    assert client.get("/api/finance").status_code == 401
    r = client.get("/api/finance", headers=auth("noa"))
    assert r.status_code == 200
    d = r.json()
    assert d["available"] and d["can_send"] is False and d["report"]["ref"] == "finance:2026-11@2026-11-30T12:00"
    assert client.get("/api/finance", headers=auth("dana")).json()["can_send"] is True


def test_csv_download_for_every_role(client, auth):
    r = client.get("/api/finance/variance.csv?period=2026-10", headers=auth("noa"))
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"] and r.text.startswith("﻿")
    assert client.get("/api/finance/variance.csv?period=nope", headers=auth("noa")).status_code == 404


def test_without_the_tariff_file_nothing_is_priced_or_sent(client, auth, tmp_path, monkeypatch):
    monkeypatch.setattr(tariff, "PATH", tmp_path / "missing.json")
    d = client.get("/api/finance", headers=auth("dana")).json()
    assert d["available"] is False and "התעריף" in d["missing"]
    assert "can_send" not in d and "request" not in d and "report" not in d and "periods" not in d
    assert client.get("/api/finance/variance.csv?period=all", headers=auth("dana")).status_code == 503
    assert client.post("/api/finance/report", headers=auth("dana")).status_code == 503
    monkeypatch.undo()
    assert client.get("/api/finance", headers=auth("dana")).json()["available"] is True


def test_report_request_roles_duplicate_and_separation_of_duties(client, auth):
    assert client.post("/api/finance/report", headers=auth("noa")).status_code == 403
    r1 = client.post("/api/finance/report", headers=auth("dana"))
    assert r1.status_code == 200, r1.text
    a = r1.json()
    assert a["created"] is True and a["status"] == "PENDING" and a["id"].startswith("ap-")
    assert a["affected"] == ["הנהלה", "דוח נובמבר 2026 (עד 30.11)"]
    assert any("2026-11-30 12:00" in x for x in a["evidence"]) and any("kWh עודפים" in x for x in a["evidence"])
    r2 = client.post("/api/finance/report", headers=auth("yossi"))
    assert r2.status_code == 200 and r2.json()["duplicate"] is True and r2.json()["created"] is False and r2.json()["id"] == a["id"]
    q = approvals.queue()
    mine = [x for x in q["pending"] + q["history"] if x["kind"] == "finance_report"]
    assert len(mine) == 1 and mine[0]["ref"] == "finance:2026-11@2026-11-30T12:00" and mine[0]["kind_he"] == "דוח כספי"
    assert mine[0]["proposed_by"] == client.get("/api/me", headers=auth("dana")).json()["name"]
    # the screen knows a request is open for these very numbers
    rq = client.get("/api/finance", headers=auth("noa")).json()["request"]
    assert rq["id"] == a["id"] and rq["same"] is True and rq["status"] == "PENDING"
    # an operator cannot decide; an engineer who did not send it can
    assert client.post(f"/api/approvals/{a['id']}/decide", json={"verdict": "approve"}, headers=auth("dana")).status_code == 403
    assert client.post(f"/api/approvals/{a['id']}/decide", json={"verdict": "reject", "note": "לבדוק שוב"},
                       headers=auth("yossi")).status_code == 200
    # once decided, a new request may be sent; the engineer who sends it cannot approve it
    r3 = client.post("/api/finance/report", headers=auth("yossi")).json()
    assert r3["created"] is True and r3["id"] != a["id"]
    assert client.post(f"/api/approvals/{r3['id']}/decide", json={"verdict": "approve"}, headers=auth("yossi")).status_code == 409
    ok = client.post(f"/api/approvals/{r3['id']}/decide", json={"verdict": "approve"}, headers=auth("eiliya"))
    assert ok.status_code == 200 and ok.json()["status"] == "APPROVED"
    rq = client.get("/api/finance", headers=auth("noa")).json()["request"]
    assert rq["id"] == r3["id"] and rq["status"] == "APPROVED" and rq["same"] is True
    log = [json.loads(x) for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines() if x.strip()]
    sent = [x for x in log if x.get("tool") == "finance_report_request"]
    assert len(sent) == 3 and [x["args"]["duplicate"] for x in sent] == [False, True, False]
    assert any(x.get("tool") == "finance_csv" for x in log)


def test_after_approval_a_new_send_is_possible_once_the_numbers_change(client, auth, monkeypatch):
    """Runs after the approval above. The plant clock moves an hour: new numbers, a new ref, and the send is open again."""
    v = copy.deepcopy(finance.view())
    approved = client.get("/api/finance", headers=auth("dana")).json()["request"]
    assert approved["status"] == "APPROVED" and approved["same"] is True
    v["as_of"] = "2026-11-30T13:00"
    v["report"] = finance.report(v)
    monkeypatch.setattr(finance, "view", lambda: v)
    d = client.get("/api/finance", headers=auth("dana")).json()
    assert d["report"]["ref"] == "finance:2026-11@2026-11-30T13:00"
    assert d["request"]["id"] == approved["id"] and d["request"]["same"] is False and d["request"]["as_of"] == "2026-11-30T12:00"
    assert d["can_send"] is True
    r = client.post("/api/finance/report", headers=auth("dana")).json()
    assert r["created"] is True and r["id"] != approved["id"]
    rq = client.get("/api/finance", headers=auth("noa")).json()["request"]
    assert rq["id"] == r["id"] and rq["same"] is True and rq["status"] == "PENDING"
    q = approvals.queue()
    assert any(x["id"] == approved["id"] and x["status"] == "APPROVED" for x in q["history"])
