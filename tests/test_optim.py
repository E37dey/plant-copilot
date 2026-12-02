"""Forecast and optimisation screen, at two plant clocks: the history built to day 90 (the pump wear still rising) and
the same history 48 hours later (day 92, the wear stopped at day 90 and the signal is flat).

The optimiser is the exact optimum of the grid problem (against brute force), keeps every constraint and the daily
volume, prefers no peak over-production among equal-cost plans, prices the day as measured, and its finer-grid gap is
stated; the yearly figure is a range per tariff pattern from that pattern's own days. The forecast says "above" only
from the measured value (the same number the maintenance screen shows), says when the trend stopped, uses the
datasheet limits, and backtests each limit on its own. Roles, approval, duplicate, audit."""

from __future__ import annotations

import itertools
import json
import math
import random
import re
import sqlite3
import statistics
import time
from datetime import date, datetime, timedelta

import pytest

from plant_copilot import analytics, approvals, config, optim, tariff
from plant_copilot.historian import latest_ts, open_ro
from plant_copilot.simulator import DESIGN_PERM, build_history

END = datetime(2026, 11, 30, 12)
FP = {k: v for k, v in optim.params()["forecast"].items() if k != "signals"}
SIG_VIB = {"unit": "mm/s", "decimals": 2}


@pytest.fixture(scope="module", autouse=True)
def historian(tmp_path_factory):
    saved = (config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH)
    d = tmp_path_factory.mktemp("optim")
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = d, d / "historian.db", d / "audit.jsonl"
    sim = build_history(path=config.DB_PATH, offline=True, end=END, seed=7)
    yield sim
    sim.con.close()
    config.DATA_DIR, config.DB_PATH, config.AUDIT_PATH = saved


@pytest.fixture(scope="module")
def d92(tmp_path_factory):
    """The same plant two days later: what POST /api/advance?hours=24 twice does (48 hourly steps)."""
    p = tmp_path_factory.mktemp("optim92") / "d92.db"
    sim = build_history(path=p, offline=True, end=END, seed=7)
    sim.run_until(sim.clock + timedelta(hours=47))
    yield p
    sim.con.close()


@pytest.fixture
def con():
    c = open_ro()
    yield c
    c.close()


@pytest.fixture
def con92(d92):
    c = open_ro(d92)
    yield c
    c.close()


def _days_of(con, season: str, day_type: str) -> list[str]:
    return [d for d in optim.full_days(con)
            if tariff.rate_at(datetime.fromisoformat(d) + timedelta(hours=12))["season"] == season
            and tariff.day_type(date.fromisoformat(d)) == day_type]


# ---------------------------------------------------------------- the optimiser is exact on its grid
def _switches(ns, avail, nb, ab):
    """Independent count of voluntary stops/starts (not the module's helper)."""
    out = 0
    prev_n, prev_a = nb, ab
    for n, a in zip(ns, avail):
        if n != prev_n and a == prev_a:
            out += 1
        prev_n, prev_a = n, a
    return out


def _plans(d, av, c, *, q_min, q_max, tank_m3, step, start_frac, max_switches, min_trains, n_before, avail_before):
    """Every feasible plan of a small instance: (cost, x per hour)."""
    K = int(round(tank_m3 / step)) if tank_m3 > 0 else 0
    k0 = int(round(start_frac * K))
    out = []
    for ks in itertools.product(range(K + 1), repeat=len(d) - 1):
        lv = (k0,) + ks + (k0,)
        xs = [d[h] + (lv[h + 1] - lv[h]) * step for h in range(len(d))]
        for ns in itertools.product(*[range(min(min_trains, a), a + 1) for a in av]):
            if any(not (n * q_min - 1e-9 <= x <= n * q_max + 1e-9) for n, x in zip(ns, xs)):
                continue
            if _switches(ns, av, n_before, avail_before) > max_switches:
                continue
            out.append((sum(ci * x for ci, x in zip(c, xs)), xs))
    return out


def _instance(seed):
    g = random.Random(seed)
    H = g.choice([3, 4, 5])
    av = [g.choice([1, 2, 2]) for _ in range(H)]
    kw = dict(q_min=2.0, q_max=5.0, tank_m3=float(g.choice([0, 2, 3, 4])), step=1.0, start_frac=g.choice([0.0, 0.5, 1.0]),
              max_switches=g.choice([0, 1, 2]), min_trains=1, n_before=g.choice([1, 2]), avail_before=g.choice([1, 2]))
    d = [round(g.uniform(2.0, 5.0) * a, 2) for a in av]               # an actual that the flow limits allow
    return g, H, av, kw, d


@pytest.mark.parametrize("seed", range(40))
def test_dynamic_programme_equals_brute_force_on_small_instances(seed):
    g, H, av, kw, d = _instance(seed)
    c = [round(g.uniform(0.2, 1.5), 3) for _ in range(H)]
    sol = optim.solve(d, av, c, **kw)
    plans = _plans(d, av, c, **kw)
    if not plans:
        assert sol is None and optim.solve(d, av, c, plan=False, **kw) is None
        return
    best = min(p[0] for p in plans)
    assert sol is not None and sol["cost"] == pytest.approx(best, abs=1e-9)
    assert optim.solve(d, av, c, plan=False, **kw)["cost"] == pytest.approx(best, abs=1e-9)   # the cost-only path
    # the returned plan is itself feasible and costs what it says
    K = int(round(kw["tank_m3"] / kw["step"])) if kw["tank_m3"] else 0
    assert sum(sol["x"]) == pytest.approx(sum(d), abs=1e-9)
    assert sum(ci * x for ci, x in zip(c, sol["x"])) == pytest.approx(sol["cost"], abs=1e-9)
    assert all(n * kw["q_min"] - 1e-9 <= x <= n * kw["q_max"] + 1e-9 for n, x in zip(sol["n"], sol["x"]))
    assert all(0 <= lv <= K * kw["step"] + 1e-9 for lv in sol["level_after"])
    assert _switches(sol["n"], av, kw["n_before"], kw["avail_before"]) <= kw["max_switches"]


@pytest.mark.parametrize("seed", range(40))
def test_tie_break_keeps_the_cost_and_avoids_peak_overproduction_unless_forced(seed):
    g, H, av, kw, d = _instance(seed + 100)
    peak = [g.random() < 0.4 for _ in range(H)]
    c = [1.0 if p else 0.4 for p in peak]                              # equal prices inside a block: many ties
    plans = _plans(d, av, c, **kw)
    sol = optim.solve(d, av, c, peak=peak, tie_break=True, **kw)
    if not plans:
        assert sol is None
        return
    best = min(p[0] for p in plans)
    over = lambda xs: sum(max(0.0, x - a) for x, a, p in zip(xs, d, peak) if p)  # noqa: E731
    forced = min(over(xs) for cost, xs in plans if cost <= best + 1e-9)
    assert sol["cost"] == pytest.approx(best, abs=1e-9)                # the tie-break never changes the cost optimum
    assert over(sol["x"]) == pytest.approx(forced, abs=1e-9)           # above demand in a peak hour only when forced


def test_a_real_day_keeps_every_constraint_and_the_volume(con):
    prm = optim.params()
    lim = optim._limits(prm)
    assert lim["step"] == 1 and lim["q_max"] == pytest.approx(1.1 * DESIGN_PERM) and lim["q_min"] == pytest.approx(0.8 * DESIGN_PERM)
    for day in _days_of(con, "summer", "weekday")[-3:] + optim.full_days(con)[-3:]:
        inp = optim.day_inputs(con, day)
        d, av = [h["m3"] for h in inp["hours"]], [h["n"] for h in inp["hours"]]
        price = [inp["sec"] * r["ils_kwh"] for r in optim.day_rates(day)]
        sol = optim.solve(d, av, price, n_before=inp["n_before"], avail_before=inp["n_before"], **lim)
        assert sol is not None
        assert optim.solve(d, av, price, n_before=inp["n_before"], avail_before=inp["n_before"], plan=False,
                           **lim)["cost"] == pytest.approx(sol["cost"], abs=1e-6)
        assert sum(sol["x"]) == pytest.approx(sum(d), abs=1e-6)                     # the same daily volume
        assert sol["level_after"][-1] == pytest.approx(sol["start_level"])          # the tank ends where it started
        assert all(1 <= n <= a for n, a in zip(sol["n"], av))                       # a train in CIP never runs
        assert all(n * lim["q_min"] - 1e-6 <= x <= n * lim["q_max"] + 1e-6 for n, x in zip(sol["n"], sol["x"]))
        assert all(-1e-6 <= lv <= lim["tank_m3"] + 1e-6 for lv in sol["level_after"])
        assert _switches(sol["n"], av, inp["n_before"], inp["n_before"]) <= lim["max_switches"]
        assert sol["cost"] <= sum(x * p for x, p in zip(d, price)) + 1e-6            # never worse than what happened


def test_a_finer_grid_gains_little_and_the_gap_is_stated(con):
    """The answer is the optimum of the 1 m3 grid problem. A 4x finer grid saves a little more; the screen says how much."""
    sw = _days_of(con, "summer", "weekday")[-1]
    prm = optim.params()
    inp, rates = optim.day_inputs(con, sw), optim.day_rates(sw)
    s = {st: optim.day_saving(inp, rates, prm, step=st) for st in (10, 2, 1, 0.25, 0.1)}
    assert s[10] < s[2] < s[1] <= s[0.25] <= s[0.1] + 1e-6                    # converges as the grid gets finer
    assert (s[0.1] - s[1]) / s[0.1] < 0.02                                    # the 1 m3 grid is within 2% of a 0.1 m3 grid
    sens = optim.overview(con, sw)["sensitivity"]
    assert sens["grid"]["step"] == 1 and sens["grid"]["fine_step"] == 0.25
    assert sens["grid"]["fine_saving"] == round(s[0.25]) and sens["grid"]["gap_pct"] == round(100 * (s[0.25] - s[1]) / s[0.25], 1)
    ov = optim.overview(con, sw)
    assert "אופטימום של הבעיה עם צעדי מיכל של" in ov["method"] and "1 m³" in ov["method"] and "0.25 m³" in ov["method"]


def test_cost_is_measured_and_the_plan_is_measured_minus_the_modelled_saving(con):
    hv = json.loads(tariff.PATH.read_text(encoding="utf-8"))["energy_component_agorot_per_kwh"][
        "high_voltage_מתח_גבוה_all_IEC_consumption"]
    sw = _days_of(con, "summer", "weekday")[-1]
    sf = _days_of(con, "summer", "friday_and_holiday_eve")[-1]
    tw = _days_of(con, "transition", "weekday")[-1]
    ts = _days_of(con, "transition", "saturday_and_holiday")[-1]
    r = optim.day_rates(sw)
    assert r[18]["ils_kwh"] == pytest.approx(hv["summer"]["peak"] / 100) and r[22]["block"] == "peak"      # 17:00-23:00
    assert r[16]["ils_kwh"] == pytest.approx(hv["summer"]["off_peak"] / 100) and r[23]["block"] == "off_peak"
    assert {x["ils_kwh"] for x in optim.day_rates(sf)} == {hv["summer"]["off_peak"] / 100}               # Friday: no peak
    rt = optim.day_rates(tw)
    assert rt[17]["ils_kwh"] == pytest.approx(hv["transition"]["peak"] / 100) and rt[22]["block"] == "off_peak"
    assert {x["block"] for x in optim.day_rates(ts)} == {"off_peak"}
    winter_sat = datetime(2026, 12, 5)                                                                     # a Saturday
    assert tariff.day_type(winter_sat) == "saturday_and_holiday"
    assert tariff.rate_at(winter_sat + timedelta(hours=18))["ils_kwh"] == pytest.approx(hv["winter"]["peak"] / 100)
    # cost as it ran: the energy measured in each hour x the official rate of that hour
    p = optim.overview(con, sw)["day_plan"]
    exp = sum(row["kwh"] * tariff.rate_at(datetime.fromisoformat(row["ts"]))["ils_kwh"]
              for row in optim.day_inputs(con, sw)["hours"])
    assert p["measured_ils"] == pytest.approx(exp, abs=0.01)
    assert "actual_ils" not in p                                                  # one actual figure, not two
    assert p["plan_ils"] == pytest.approx(p["measured_ils"] - p["saving_ils"], abs=0.01)
    assert all(h["rate_ils_kwh"] == tariff.rate_at(datetime.fromisoformat(h["ts"]))["ils_kwh"] for h in p["hours"])
    assert "העלות בפועל" in p["statement"] and f"₪{round(p['measured_ils']):,}" in p["statement"]
    assert "עם האנרגיה הממוצעת לקוב" in p["statement"]


def test_a_summer_weekday_saves_and_every_number_agrees(con):
    sw = _days_of(con, "summer", "weekday")[-1]
    ov = optim.overview(con, sw)
    p = ov["day_plan"]
    assert p["status"] == "saving" and 3 < p["saving_pct"] < 25 and p["tie_break"]
    assert p["plan_m3"] == pytest.approx(p["m3"], abs=0.5)
    # "shifted out of peak" is the reduction of peak-hour production, the same number in every place
    assert p["shifted_m3"] == p["peak_actual_m3"] - p["peak_plan_m3"] > 0
    assert p["peak_over_demand_m3"] == 0                                         # no peak hour above its demand
    pr = optim.proposal(con, sw)
    shifted = f"{p['shifted_m3']:,} m³"
    assert shifted in p["statement"] and any(shifted in x and "ירידה של" in x for x in pr["evidence"])
    assert ov["segments"] and ov["label"].startswith("אופטימיזציה על מודל")
    assert len(ov["ignores"]) >= 5 and any("איכות המים" in x for x in ov["ignores"])
    assert "מעל ספיקת התכנון" in ov["mechanism"] and "מיצרן" in ov["mechanism"]


def test_the_assumed_maximum_flow_drives_the_saving_not_the_tank(con):
    sw = _days_of(con, "summer", "weekday")[-1]
    prm = optim.params()
    inp, rates = optim.day_inputs(con, sw), optim.day_rates(sw)
    s = optim.overview(con, sw)["sensitivity"]
    by = {x["frac"]: x["saving"] for x in s["max_flow"]}
    assert by[1.05] < by[1.1] == s["base"] and by[1.05] > 0
    assert optim.day_saving(inp, rates, prm, max_flow_frac=1.0) is None             # at design flow: no feasible plan
    assert optim.day_saving(inp, rates, prm, max_flow_frac=1.02) < by[1.05]
    tank = {x["factor"]: x["saving"] for x in s["tank"]}
    assert abs(tank[0.5] - s["base"]) <= 0.02 * s["base"] and tank[2.0] == s["base"]  # the tank hardly matters
    assert optim.day_saving(inp, rates, prm, tank_m3=0) == 0
    assert 0 < s["no_switches"] < s["base"]


def test_no_saving_is_reported_when_the_plan_cannot_move(con, monkeypatch):
    fri = _days_of(con, "transition", "friday_and_holiday_eve")[-1]               # a flat tariff: no peak hour
    p = optim.overview(con, fri)["day_plan"]
    assert p["status"] == "no_move" and p["saving_ils"] == 0 and p["flat_tariff"] and "שטוח" in p["statement"]
    assert all(h["plan_m3"] == h["actual_m3"] for h in p["hours"]) and p["plan_ils"] == p["measured_ils"]
    tw = _days_of(con, "transition", "weekday")[-1]                               # the peak is a few agorot dearer
    q = optim.overview(con, tw)["day_plan"]
    assert q["status"] == "near_optimal" and 0 < q["saving_pct"] < 1.0 and "קרובה לאופטימום" in q["statement"]
    with pytest.raises(ValueError):
        optim.proposal(con, tw)
    prm = optim.params()
    prm["schedule"]["tank_usable_m3"] = 0                                         # no tank: nothing can move
    monkeypatch.setattr(optim, "params", lambda: prm)
    monkeypatch.setattr(optim, "_cached", lambda key, fn: fn())
    z = optim.overview(con, _days_of(con, "summer", "weekday")[-1])["day_plan"]
    assert z["status"] == "no_move" and z["saving_ils"] == 0 and z["plan_ils"] == z["measured_ils"]


def test_a_cold_overview_answers_in_a_couple_of_seconds(con, monkeypatch):
    monkeypatch.setattr(optim, "_cache", {})
    t0 = time.perf_counter()
    optim.overview(con)
    assert time.perf_counter() - t0 < 3.0


# ---------------------------------------------------------------- the yearly estimate
def _check_annual(con, a):
    sc = tariff.schedule("hv")
    prm = optim.params()
    assert a["label"] == optim.ANNUAL_LABEL == "הערכה, תלויה בעיקר בספיקה המרבית לקו"
    assert a["fracs"] == [1.05, 1.1] and sum(x["days"] for x in a["patterns"]) == 365
    lo, hi = a["range_ils"]
    assert lo % 1000 == 0 and hi % 1000 == 0 and 0 < lo < hi
    covered = [x for x in a["patterns"] if x["missing"] is None]
    assert lo == round(sum(x["per_year"][0] for x in covered) / 1000) * 1000
    assert hi == round(sum(x["per_year"][1] for x in covered) / 1000) * 1000
    assert a["covered_days"] == sum(x["days"] for x in covered)
    for x in a["patterns"]:
        if x["missing"]:
            assert x["per_day"] is None and x["per_year"] is None                # no number, not in the total
        elif x["flat"]:
            assert x["per_day"] == [0, 0]
    # a pattern's per-day figure comes only from the history days of that pattern
    sw = next(x for x in a["patterns"] if x["key"] == "summer:weekday")
    days = [d for d in optim.full_days(con) if tuple(r["ils_kwh"] for r in optim.day_rates(d, sched=sc))
            == tuple(r["ils_kwh"] for r in optim.day_rates(_days_of(con, "summer", "weekday")[-1], sched=sc))]
    assert sw["hist_days"] == len(days)
    exp = statistics.mean(optim.day_saving(optim.day_inputs(con, d), optim.day_rates(d), prm, max_flow_frac=1.1)
                          for d in days)
    assert sw["per_day"][1] == round(exp)
    return {x["key"]: x for x in a["patterns"]}


def test_the_yearly_figure_is_a_range_per_pattern_and_winter_is_missing(con):
    a = optim.overview(con)["annual"]
    by = _check_annual(con, a)
    w = next(x for k, x in by.items() if k.startswith("winter"))
    assert w["hist_days"] == 0 and w["missing"] == "אין יום חורף בהיסטוריה"
    assert a["covered_days"] == 365 - w["days"] and "לא כלול" in a["text"] and "אין יום חורף בהיסטוריה" in a["text"]
    assert f"₪{a['range_ils'][0]:,}" in a["text"] and f"₪{a['range_ils'][1]:,}" in a["text"]


def test_the_yearly_figure_two_days_later(con92):
    a = optim.overview(con92)["annual"]
    by = _check_annual(con92, a)
    w = next(x for k, x in by.items() if k.startswith("winter"))                  # one winter day is not enough
    assert w["hist_days"] == 1 and w["per_day"] is None and "רק יום אחד" in w["missing"] and "לא כלול" in a["text"]


# ---------------------------------------------------------------- the trend forecast (known answers)
def _pts(vals, start=date(2026, 9, 1)):
    return [{"d": (start + timedelta(days=i)).isoformat(), "v": v} for i, v in enumerate(vals)]


def test_trend_forecast_finds_the_known_crossing():
    pts = _pts([1.0 + 0.5 * i for i in range(10)])                        # +0.5 a day, last value 5.5
    tr = optim.trend(pts, FP)
    assert tr["significant"] and not tr["stalled"] and tr["slope"] == pytest.approx(0.5) and tr["level"] == pytest.approx(5.5)
    c = optim.crossing(tr, 8.0, FP, 5.5)                                  # 2.5 above the level: 5 days
    assert c["status"] == "range" and c["days_lo"] == pytest.approx(5.0) and c["days_hi"] == pytest.approx(5.0)
    g = random.Random(3)
    noisy = _pts([2.0 + 0.2 * i + g.gauss(0, 0.05) for i in range(20)])
    tr = optim.trend(noisy, FP)
    true_days = (6.0 - (2.0 + 0.2 * 19)) / 0.2                           # from the true level of the last day
    c = optim.crossing(tr, 6.0, FP, noisy[-1]["v"])
    assert tr["lo"] <= 0.2 <= tr["hi"] and c["status"] == "range"
    assert c["days_lo"] - 1 <= true_days <= c["days_hi"] + 1
    # dates from the exact days, never rounded first: 2.04 days after the last day is the third calendar day
    assert optim._date_after("2026-09-10", 2.04) == "2026-09-13" and optim._date_after("2026-09-10", 2.0) == "2026-09-12"
    st = optim._statement({"status": "range", "days_lo": 2.04, "days_hi": 6.5}, tr, {"v": 6.0, "name": "x"}, SIG_VIB, FP,
                          "2026-09-10", 5.8)
    assert "בין 13.09.2026 ל-17.09.2026" in st                            # a range is always two dates


def test_above_is_decided_only_from_the_measured_value():
    pts = _pts([3.0 + 0.1 * i for i in range(17)])                        # the fitted line ends at 4.6
    tr = optim.trend(pts, FP)
    assert tr["level"] == pytest.approx(4.6) and not tr["stalled"]
    lim = {"v": 4.5, "name": "סף התראה"}
    c = optim.crossing(tr, 4.5, FP, 4.47)                                 # the line is at the limit, the measured is not
    st = optim._statement(c, tr, lim, SIG_VIB, FP, pts[-1]["d"], 4.47)
    assert c["status"] == "line_at" and "קו המגמה" in st and "עדיין מתחת" in st and "כבר מעל" not in st
    c = optim.crossing(tr, 4.5, FP, 4.5)
    st = optim._statement(c, tr, lim, SIG_VIB, FP, pts[-1]["d"], 4.5)
    assert c["status"] == "above" and "הערך הנמדד ב-24 השעות האחרונות" in st and "כבר מעל" in st and "זה המצב היום" in st
    # a fitted value is never called the state of today
    for status in ("range", "range_open", "no_trend", "stalled", "beyond", "away", "line_at"):
        cc = {"status": status, "days_lo": 3.0, "days_hi": None if status != "range" else 5.0}
        assert "המצב היום" not in optim._statement(cc, tr | {"recent_slope": 0.0, "stall_reason": "slope"}, lim, SIG_VIB,
                                                  FP, pts[-1]["d"], 4.4)


def test_a_trend_that_stopped_gets_no_date():
    g = random.Random(5)
    ramp = [2.0 + 0.11 * i + g.gauss(0, 0.02) for i in range(30)]
    flat = [ramp[-1] + g.gauss(0, 0.02) for _ in range(3)]               # the wear stops: three flat days
    pts = _pts(ramp + flat)
    tr = optim.trend(pts, FP)
    # three flat days already pull the window's own slope to "not significant"; the window before them was rising
    assert tr["stalled"] and tr["stall_reason"] == "slope" and abs(tr["rise_slope"] - 0.11) < 0.02
    assert tr["recent_slope"] < 0.5 * tr["rise_slope"]
    c = optim.crossing(tr, 7.1, FP, flat[-1])
    st = optim._statement(c, tr, {"v": 7.1, "name": "סף הפסקה"}, SIG_VIB, FP, pts[-1]["d"], flat[-1])
    assert c["status"] == "stalled" and "המגמה נעצרה בימים האחרונים: אין חיזוי חצייה" in st and "עלייה מובהקת עד" in st
    # while the signal keeps rising with this noise, the check stays quiet
    quiet = sum(optim.trend(_pts([2.0 + 0.11 * i + random.Random(s).gauss(0, 0.02) for i in range(20)]), FP)["stalled"]
                for s in range(200))
    assert quiet <= 6


def test_no_significant_trend_and_too_little_history_are_said():
    sig_rate = sum(optim.trend(_pts([2.0 + random.Random(s).gauss(0, 0.05) for _ in range(7)]), FP)["significant"]
                   for s in range(400)) / 400
    assert sig_rate < 0.10
    flat = _pts([2.0, 2.1, 1.9, 2.05, 1.95, 2.1, 1.9, 2.0, 2.08, 1.93, 2.02, 1.97, 2.06, 1.94])
    tr = optim.trend(flat, FP)
    c = optim.crossing(tr, 4.5, FP, 1.94)
    assert not tr["significant"] and c["status"] == "no_trend"
    assert "אין מגמה מובהקת" in optim._statement(c, tr, {"v": 4.5, "name": "x"}, SIG_VIB, FP, flat[-1]["d"], 1.94)
    falling = _pts([60 - 0.3 * i for i in range(10)])
    assert optim.crossing(optim.trend(falling, FP), 80, FP, 57.3)["status"] == "away"
    short = _pts([2.0, 2.1, 2.2, 2.3, 2.4])
    tr = optim.trend(short, FP)
    assert tr["status"] == "short" and optim.crossing(tr, 4.5, FP, 2.4)["status"] == "short"
    assert "רק 5 ימים" in optim._statement({"status": "short"}, tr, {"v": 4.5, "name": "x"}, SIG_VIB, FP, short[-1]["d"])
    slow = _pts([2.0 + 0.001 * i for i in range(10)])                    # significant, but the limit is years away
    assert optim.crossing(optim.trend(slow, FP), 4.5, FP, 2.009)["status"] == "beyond"


def test_backtest_stands_at_earlier_days_and_scores_against_what_happened():
    g = random.Random(9)
    vals = [2.0 + g.gauss(0, 0.02) for _ in range(30)] + [2.0 + 0.2 * (i + 1) + g.gauss(0, 0.02) for i in range(20)]
    pts = _pts(vals)
    bt = optim.backtest(pts, 3.5, FP)
    first = next(p["d"] for p in pts if p["v"] >= 3.5)
    assert bt["limit"] == 3.5 and bt["crossed_on"] == first and bt["note"] is None and bt["counts"]["false_alarm"] == 0
    assert bt["counts"]["short"] == 6 and bt["counts"]["quiet_ok"] > 10                  # quiet while it was flat
    assert bt["scored"] >= 3 and bt["forecasts"] >= bt["scored"]
    assert bt["mean_hit_width_days"] is not None
    assert bt["mean_miss_err_days"] is None or bt["mean_miss_err_days"] < 2              # over the misses only
    for r in bt["records"]:                                                             # it never saw the future
        if r["status"] in optim.DATED:
            assert r["as_of"] < first and r["actual"] == (date.fromisoformat(first) - date.fromisoformat(r["as_of"])).days
        if r.get("outcome") == "hit":
            assert math.ceil(r["lo"] - 1e-9) <= r["actual"] and (r["hi"] is None or r["actual"] <= math.ceil(r["hi"] - 1e-9))
    # a jump the trend could not see coming is a miss, and it is counted
    jump = _pts([2.0 + g.gauss(0, 0.02) for _ in range(20)] + [4.0 + g.gauss(0, 0.02) for _ in range(5)])
    assert optim.backtest(jump, 3.5, FP)["counts"]["missed"] >= 5
    # a limit never crossed: no hit can be checked, only false alarms
    never = optim.backtest(_pts([2.0 + 0.1 * i for i in range(20)] + [3.9 + g.gauss(0, 0.02) for _ in range(20)]), 4.5, FP)
    assert never["crossed_on"] is None and never["note"] == optim.NO_CROSSING_NOTE
    assert never["note"] == "אין בהיסטוריה חצייה של הסף, ולכן אין מול מה לבדוק פגיעות; נבדקות רק אזעקות שווא"
    assert never["counts"]["hit"] == never["counts"]["early"] == never["counts"]["late"] == never["counts"]["missed"] == 0
    assert never["counts"]["false_alarm"] > 0                                           # the ramp said 4.5 was coming
    # every dated forecast lands in exactly one column, and the undated days are counted apart
    for b in (bt, never, optim.backtest(jump, 3.5, FP)):
        c = b["counts"]
        assert c["hit"] + c["early"] + c["late"] + c["false_alarm"] + c["open"] == b["forecasts"]
        assert sum(c.values()) == len(b["records"])


# ---------------------------------------------------------------- the limits are the datasheet's
def test_limits_are_the_datasheet_and_the_maintenance_zones(con, tmp_path):
    src = (config.ROOT / "docs" / "make_synthetic_docs.py").read_text(encoding="utf-8")
    assert '"id": "DS-HPP-101"' in src
    vib = re.search(r'\["רעידות במיסב, mm/s RMS", "[^"]*", "([\d.]+)", "([\d.]+)"\]', src)
    brg = re.search(r'\["טמפרטורת מיסב, °C", "[^"]*", "([\d.]+)", "([\d.]+)"\]', src)
    fp = optim.params()["forecast"]
    assert [x["v"] for x in fp["signals"]["vib"]["limits"]] == [float(vib[1]), float(vib[2])] == [4.5, 7.1]
    assert [x["v"] for x in fp["signals"]["bearing"]["limits"]] == [float(brg[1]), float(brg[2])] == [85, 95]
    assert fp["limits_source"] == "לפי גיליון הנתונים DS-HPP-101 (סינתטי)"
    f = optim.forecast(con, "A", "vib")
    assert f["limits_source"] == fp["limits_source"] and "DS-HPP-101" in f["limits_note"] and "לדוגמה" not in f["limits_note"]
    # the maintenance screen's vibration zones change exactly at the same values, and "above" follows them
    p = tmp_path / "zones.db"
    dst = sqlite3.connect(p)
    con.backup(dst)
    since = (datetime.fromisoformat(latest_ts(con)) - timedelta(hours=24)).isoformat(timespec="minutes")
    for v, zone, above in ((4.49, "B", []), (4.5, "C", [4.5]), (7.09, "C", [4.5]), (7.1, "D", [4.5, 7.1])):
        dst.execute("UPDATE readings SET vib_mm_s=? WHERE train='A' AND ts>=?", (v, since))
        dst.commit()
        c2 = open_ro(p)
        try:
            t = analytics.pump_telemetry(c2, "A", days=3)
            fz = optim.forecast(c2, "A", "vib")
        finally:
            c2.close()
        assert t["now"]["vib"]["value"] == fz["now_v"] == v and t["vib_zone"] == fz["zone"] == zone
        assert [x["v"] for x in fz["limits"] if x["status"] == "above"] == above
    dst.close()


# ---------------------------------------------------------------- the forecast on the plant, at both clocks
def _agrees_with_maintenance(c, f, train, key):
    t = analytics.pump_telemetry(c, train, days=10)
    assert f["now_v"] == t["now"][key]["value"]
    for x in f["limits"]:
        assert (x["status"] == "above") == (t["now"][key]["value"] >= x["v"])
        assert ("כבר מעל" in x["statement"]) == (x["status"] == "above")
        assert x["backtest"]["limit"] == x["v"]                            # each limit has its own backtest


def test_forecast_on_the_plant_at_day_90(con):
    a = optim.forecast(con, "A", "vib")
    assert a["label"] == optim.TREND_LABEL and a["trend"]["significant"] and a["trend"]["slope"] > 0.05
    _agrees_with_maintenance(con, a, "A", "vib")
    by = {x["v"]: x for x in a["limits"]}
    assert a["now_v"] < 4.5 and by[4.5]["status"] in ("range", "range_open", "line_at")
    assert by[7.1]["status"] in ("range", "range_open") and by[7.1]["date_lo"] > a["as_of"]
    assert by[7.1]["date_hi"] and by[7.1]["date_hi"] >= by[7.1]["date_lo"]
    for x in a["limits"]:                                              # nothing crossed in this history
        assert x["backtest"]["crossed_on"] is None and x["backtest"]["note"] == optim.NO_CROSSING_NOTE
    b = optim.forecast(con, "B", "vib")
    _agrees_with_maintenance(con, b, "B", "vib")
    assert all(x["status"] == "no_trend" for x in b["limits"]) and "אין מגמה מובהקת" in b["statement"]
    bb = optim.forecast(con, "B", "bearing")
    _agrees_with_maintenance(con, bb, "B", "bearing")
    assert all(x["status"] in ("away", "no_trend") for x in bb["limits"])
    with pytest.raises(KeyError):
        optim.daily_signal(con, "A", "power_kw; DROP TABLE readings")


def test_forecast_on_the_plant_at_day_92_says_the_trend_stopped(con92):
    a = optim.forecast(con92, "A", "vib")
    _agrees_with_maintenance(con92, a, "A", "vib")
    assert a["trend"]["significant"] and a["trend"]["stalled"]
    assert a["now_v"] < 4.5 and all(x["status"] == "stalled" for x in a["limits"])
    assert all("המגמה נעצרה בימים האחרונים: אין חיזוי חצייה" in x["statement"] for x in a["limits"])
    assert all("date_lo" not in x for x in a["limits"])
    # the signal now hovers at the alarm limit: whether a daily median touched 4.5 is up to the noise. Either way the
    # backtest's truth is the daily median, every dated forecast is scored, and a touch while the measured value is
    # below the limit is said in words, so the two numbers never read as a contradiction
    b4 = {x["v"]: x for x in a["limits"]}[4.5]["backtest"]
    first = next((p["d"] for p in a["series"] if p["v"] >= 4.5), None)
    c4 = b4["counts"]
    assert b4["crossed_on"] == first and b4["forecasts"] > 0
    assert c4["hit"] + c4["early"] + c4["late"] + c4["false_alarm"] + c4["open"] == b4["forecasts"]
    if first is None:
        assert b4["note"] == optim.NO_CROSSING_NOTE and c4["hit"] == 0 and c4["false_alarm"] + c4["open"] == b4["forecasts"]
    else:
        assert b4["note"] is None and b4["scored"] > 0
        assert "האות נע סביב הסף" in b4["cross_note"] and optim._dmy(first) in b4["cross_note"]
    assert {x["v"]: x for x in a["limits"]}[7.1]["backtest"]["note"] == optim.NO_CROSSING_NOTE
    ab = optim.forecast(con92, "A", "bearing")
    _agrees_with_maintenance(con92, ab, "A", "bearing")
    assert all(x["status"] in ("stalled", "no_trend") for x in ab["limits"])
    for key, sig in (("vib", "vib"), ("bearing", "bearing")):
        _agrees_with_maintenance(con92, optim.forecast(con92, "B", sig), "B", key)


# ---------------------------------------------------------------- the API: two screens, one pump; roles; approval
def _client(monkeypatch, d, path):
    from fastapi.testclient import TestClient
    from plant_copilot import web

    monkeypatch.setenv("PLANT_TICKER", "0")
    monkeypatch.setenv("PLANT_OPCUA", "0")
    monkeypatch.setattr(web, "build_history", lambda offline=False: build_history(path=path, offline=True, end=END))
    return TestClient(web.app)


def test_the_two_screens_agree_on_the_pump_at_both_clocks(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "historian.db")
    monkeypatch.setattr(config, "AUDIT_PATH", tmp_path / "audit.jsonl")
    monkeypatch.setenv("PLANT_DEMO_CONTROLS", "1")
    with _client(monkeypatch, tmp_path, config.DB_PATH) as cl:
        yossi = {"Authorization": "Bearer " + cl.post("/api/login", json={"user": "yossi", "pin": "3333"}).json()["token"]}
        seen = []
        for clock in range(2):
            for tr in ("A", "B"):
                pump = cl.get(f"/api/equipment/pump/{tr}", headers=yossi).json()
                for sig, key in (("vib", "vib"), ("bearing", "bearing")):
                    f = cl.get("/api/optim/forecast", params={"train": tr, "signal": sig}, headers=yossi).json()
                    assert f["now_v"] == pump["now"][key]["value"]
                    if sig == "vib":
                        assert f["zone"] == pump["vib_zone"]
                    for x in f["limits"]:
                        assert (x["status"] == "above") == (pump["now"][key]["value"] >= x["v"])
                        assert ("כבר מעל" in x["statement"]) == (x["status"] == "above")
                    if tr == "A" and sig == "vib":
                        seen.append(f)
            if clock == 0:
                for _ in range(2):
                    r = cl.post("/api/advance", params={"hours": 24}, headers=yossi)
                    assert r.status_code == 200 and r.json()["advanced_hours"] == 24
        assert seen[1]["as_of"] > seen[0]["as_of"]
        assert all(x["status"] == "stalled" for x in seen[1]["limits"])       # 48 hours later the screen says it stopped


def test_roles_approval_request_per_pattern_and_duplicate(monkeypatch):
    with _client(monkeypatch, config.DATA_DIR, config.DATA_DIR / "web_optim.db") as cl:
        def login(user, pin):
            return {"Authorization": "Bearer " + cl.post("/api/login", json={"user": user, "pin": pin}).json()["token"]}

        noa, dana, yossi = login("noa", "4444"), login("dana", "1111"), login("yossi", "3333")
        assert cl.get("/api/optim").status_code == 401
        o = cl.get("/api/optim", headers=noa).json()
        assert o["available"] and o["can_propose"] is False and o["day_plan"]["hours"] and "annual" in o
        summers = [c["d"] for c in o["choices"] if c["season_he"] == "קיץ" and c["has_peak"]]
        summer, other = summers[-1], summers[-2]
        assert cl.get("/api/optim", params={"day": "2026-13-45"}, headers=noa).status_code in (404, 422)
        f = cl.get("/api/optim/forecast", params={"train": "A", "signal": "vib"}, headers=noa)
        assert f.status_code == 200 and f.json()["label"] == optim.TREND_LABEL
        assert cl.post("/api/optim/propose", headers=noa, json={"day": summer}).status_code == 403     # viewer reads only
        near = o["day"]                                                                                 # a transition day
        assert cl.post("/api/optim/propose", headers=dana, json={"day": near}).status_code == 409        # nothing to propose
        before = len(approvals.queue()["pending"])
        r = cl.post("/api/optim/propose", headers=dana, json={"day": summer})
        assert r.status_code == 200
        item = r.json()
        assert item["id"].startswith("ap-") and item["status"] == "PENDING" and not item.get("duplicate")
        assert item["title"].startswith("דפוס הפעלה לימי חול (א'-ה') בקיץ") and item["pattern"]["key"] == "summer:weekday"
        assert "לא כותב לבקר" in item["action"] and item["saving_ils"] > 0 and len(item["evidence"]) >= 8
        # the approval evidence carries the same rounded yearly range and its labels as the screen
        ov = cl.get("/api/optim", params={"day": summer}, headers=dana).json()
        lo, hi = ov["annual"]["range_ils"]
        assert item["annual_range_ils"] == [lo, hi] and item["annual_label"] == optim.ANNUAL_LABEL
        assert any(f"₪{lo:,}" in x and f"₪{hi:,}" in x and optim.ANNUAL_LABEL in x for x in item["evidence"])
        assert any("לא כלול" in x and "חורף" in x for x in item["evidence"])
        assert any("אופטימום של הבעיה עם צעדי מיכל של" in x for x in item["evidence"])
        assert len(approvals.queue()["pending"]) == before + 1
        # another summer weekday is the same pattern: the same request, not a second one
        again = cl.post("/api/optim/propose", headers=yossi, json={"day": other}).json()
        assert again["duplicate"] and again["id"] == item["id"] and len(approvals.queue()["pending"]) == before + 1
        row = next(x for x in approvals.queue()["pending"] if x["id"] == item["id"])
        assert row["kind"] == "schedule" and row["ref"] == "schedule:summer:weekday" and row["proposed_by"] == "דנה לוי"
        with pytest.raises(PermissionError):                                                           # proposer cannot approve
            approvals.decide(item["id"], "approve", "דנה לוי")
        assert ov["proposal"]["id"] == item["id"]
        assert cl.get("/api/optim", params={"day": other}, headers=noa).json()["proposal"]["id"] == item["id"]
        assert cl.post(f"/api/approvals/{item['id']}/decide", headers=yossi, json={"verdict": "approve", "note": ""}).json()["status"] == "APPROVED"
        assert cl.post("/api/optim/propose", headers=dana, json={"day": summer}).status_code == 409    # approved: refused
    log = [json.loads(x) for x in config.AUDIT_PATH.read_text(encoding="utf-8").splitlines()]
    props = [x for x in log if x["tool"] == "optim_schedule_proposal"]
    assert [p["args"]["duplicate"] for p in props] == [False, True]
    assert {p["args"]["pattern"] for p in props} == {"summer:weekday"}


def test_the_screen_words_the_optimum_with_its_grid():
    js = (config.WEB_DIR / "px_optim.js").read_text(encoding="utf-8")
    step = optim.params()["schedule"]["tank_step_m3"]
    assert f"אופטימום של הבעיה עם צעדי מיכל של {step:g} m³" in js and "מוכיח שזה האופטימום" not in js
    assert "הערכה שנתית" in js and "annual.saving_ils" not in js and "a.saving_ils" not in js
