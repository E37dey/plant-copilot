"""Forecast and optimisation screen. Deterministic code, no language model.

Part 1. Production against the official time-of-use tariff (an optimisation on a model with example assumptions).
  The simulated plant runs both trains around the clock and has no product tank: what it produced in an hour went
  out in that hour. So the hourly demand of a day is taken as the hourly production that day (historian), and the
  question is: with a product tank (an example assumption), could the same water have been made at other hours,
  for less money? The problem of one day:

      minimise    sum_h  x_h * SEC * r_h                     (r_h: tariff.rate_at of hour h, SEC: kWh/m3 of that day)
      subject to  n_h trains in service, min_trains <= n_h <= available trains of hour h (a train in CIP is not)
                  n_h * q_min <= x_h <= n_h * q_max          (q = DESIGN_PERM x the example flow fractions)
                  tank_h = tank_0 + sum_{t<=h} (x_t - d_t),  0 <= tank_h <= V, tank_24 = tank_0
                  voluntary train stops/starts <= max_switches (a change of n_h while availability is unchanged)

  tank_24 = tank_0 is the same daily volume: sum x = sum d exactly. The tank level at each hour boundary lies on a
  grid of `tank_step_m3` (1 m3); x_h follows from two consecutive levels, x_h = d_h + (k_{h+1} - k_h) * step.
  Dynamic programming over (tank level index, trains in service, stops used) finds the exact optimum OF THAT GRID
  PROBLEM (tests/test_optim.py checks it against brute-force enumeration on small instances). The grid costs a
  little: an hour can only move whole steps, so the screen also reports the saving on a 4x finer grid. Each hour's
  transition is a sliding-window minimum over the tank levels (the cost is linear in the step), computed with the
  van Herk / Gil-Werman block trick, so a 2,400-level grid takes milliseconds.

  Many plans cost the same (all peak hours of a day share one price). Among them the plan that does not produce
  above demand in a peak hour is preferred, then the one with the most even flow: a tiny convex penalty on the
  deviation from demand, far below the smallest possible cost difference, and the result is checked to cost
  exactly what the plain optimum costs (otherwise the plain optimum is kept).

  Money: the cost of a day as it ran is the MEASURED energy of each hour x the official rate of that hour. The
  saving is modelled with the day's average energy per m3, and the plan is shown as the measured cost minus it.

  The yearly figure is an estimate, not a measurement: for every tariff pattern of the calendar year (season x day
  type), the mean modelled saving of the history days OF THAT PATTERN, times the days of the pattern, at two
  values of the assumed maximum flow per train (it is what drives the saving). A pattern with no day in the
  history (winter, in a summer-to-autumn history) gets no number and is left out of the total.

Part 2. When does a degrading pump signal cross its limit (a trend forecast, not a failure model).
  Daily medians of the running hours. A Theil-Sen slope over the last `window_days` days, with the Sen (1968) 95%
  interval from the Mann-Kendall variance. A crossing date is given only if that interval excludes zero, points
  toward the limit, and the last days still follow the fitted line (a slope of the last 3 days at least half the
  window's, the last day within 3 robust sigmas of the line): when a straight line no longer describes the
  signal, the screen says the trend stopped and gives no date. "Already above" is decided only from the measured
  value of the last 24 hours, the same number the maintenance screen shows (analytics.pump_telemetry), never from
  the fitted line. The limits are the alarm and trip values of datasheet DS-HPP-101 (a synthetic document of the
  simulated plant). A backtest stands at every earlier day, sees only the data up to it, and scores what it said.
"""

from __future__ import annotations

import json
import math
import statistics
import threading
from datetime import date, datetime, timedelta

import numpy as np

from . import config, tariff
from .historian import latest_ts, rows
from .simulator import DESIGN_PERM

PARAMS_PATH = config.ROOT / "data" / "optim_params.json"
BLOCK_HE = {"peak": "פסגה", "off_peak": "שפל"}
DAY_HE = {"weekday": "א'-ה'", "friday_and_holiday_eve": "שישי", "saturday_and_holiday": "שבת"}
SEASON_IN = {"summer": "בקיץ", "winter": "בחורף", "transition": "בעונת המעבר"}
SIGNAL_COLS = {"vib_mm_s", "bearing_temp_c"}  # the columns a signal may name (they go into SQL)
TREND_LABEL = "חיזוי מגמה, לא מודל תקלות מאומת"
ANNUAL_LABEL = "הערכה, תלויה בעיקר בספיקה המרבית לקו"
NO_CROSSING_NOTE = "אין בהיסטוריה חצייה של הסף, ולכן אין מול מה לבדוק פגיעות; נבדקות רק אזעקות שווא"

# tie-break between plans of equal cost: ILS per m3 of deviation from demand, growing with the deviation (convex),
# and a heavier weight on producing above demand in a peak hour. The total stays below 2e-5 ILS a day, while two
# plans that really differ in cost differ by at least SEC x step x 0.0001 ILS (rates have 4 decimals).
TB_G = 1e-10
TB_BREAKS_M3 = (0.0, 20.0, 40.0, 80.0, 120.0, 160.0)
TB_PEAK_OVER = 100.0

_lock = threading.Lock()
_cache: dict = {}


def _l(s) -> str:
    """Keep a number with its unit together inside a Hebrew sentence (Unicode LRI/PDI)."""
    return f"⁦{s}⁩"


def _f(v, d: int = 0) -> str:
    return f"{v:,.{d}f}"


def _ils(v) -> str:
    return _l("₪" + _f(v))


def _dmy(d: str | date | datetime) -> str:
    s = d if isinstance(d, str) else d.isoformat()
    return f"{s[8:10]}.{s[5:7]}.{s[0:4]}"


def _k(v: float) -> int:
    """Rounded to thousands."""
    return int(round(v / 1000.0)) * 1000


def _days_he(n: int) -> str:
    return "יום אחד" if n == 1 else f"{n} ימים"


def params() -> dict:
    return json.loads(PARAMS_PATH.read_text(encoding="utf-8"))


def _mtime(p) -> float | None:
    try:
        return p.stat().st_mtime
    except OSError:
        return None


def _db_key(con) -> str:
    try:
        return str(con.execute("PRAGMA database_list").fetchone()[2])
    except Exception:  # noqa: BLE001
        return ""


# ============================================================== part 1: the schedule
def _winmin(W: np.ndarray, w0: int, o0: int, n_out: int, a: int, b: int) -> np.ndarray:
    """M[i] = min of W over the levels k in [o0+i-b, o0+i-a] that W holds (W row r is level w0+r), i < n_out.

    van Herk / Gil-Werman: blocks of the window length, a running minimum forward and backward inside each block,
    and every window is the minimum of one suffix and one prefix. O(levels) whatever the window length."""
    K1, C = W.shape
    L = b - a + 1
    s0 = o0 - b                            # the first level of the first window (may be outside W)
    nb = -(-(n_out - 1 + L) // L)
    P = np.full((nb * L, C), np.inf)
    i0, i1 = max(0, w0 - s0), min(nb * L, w0 + K1 - s0)
    if i1 > i0:
        P[i0:i1] = W[s0 + i0 - w0: s0 + i1 - w0]
    B = P.reshape(nb, L, C)
    pre = np.minimum.accumulate(B, axis=1).reshape(nb * L, C)
    suf = np.minimum.accumulate(B[:, ::-1], axis=1)[:, ::-1].reshape(nb * L, C)
    return np.minimum(suf[:n_out], pre[L - 1: L - 1 + n_out])


def _window(n: int, d: float, q_min: float, q_max: float, step: float, K: int) -> tuple[int, int] | None:
    """The tank steps j an hour may move with n trains: n*q_min <= d + j*step <= n*q_max, |j| <= K."""
    lo, hi = n * q_min, n * q_max
    if K:
        a = math.ceil((lo - d) / step - 1e-9)
        b = math.floor((hi - d) / step + 1e-9)
        a, b = max(a, -K), min(b, K)
    else:
        a, b = (0, 0) if lo - 1e-9 <= d <= hi + 1e-9 else (1, 0)
    return None if a > b else (a, b)


def _pen(u, peak: bool):
    """Tie-break penalty of producing u m3 above (u > 0) or below demand in one hour."""
    u = np.asarray(u, dtype=float)
    au = np.abs(u)
    v = sum(np.maximum(0.0, au - b) for b in TB_BREAKS_M3)
    if peak:
        v = v + TB_PEAK_OVER * np.maximum(0.0, u)
    return TB_G * v


def _pieces(a: int, b: int, step: float, peak: bool, tie_break: bool) -> list[tuple[int, int, float, float]]:
    """[a, b] split where the tie-break penalty is linear in j: (from, to, slope per step, value at j = 0)."""
    if not tie_break:
        return [(a, b, 0.0, 0.0)]
    cuts = {a, b + 1}
    for bk in TB_BREAKS_M3:
        for s in (bk, -bk):
            j = math.ceil(s / step - 1e-9)
            if a < j <= b:
                cuts.add(j)
    cuts = sorted(cuts)
    out = []
    for lo, nxt in zip(cuts, cuts[1:]):
        hi = nxt - 1
        p_lo = float(_pen(lo * step, peak))
        g = float(_pen((lo + 1) * step, peak)) - p_lo if hi > lo else 0.0
        out.append((lo, hi, g, p_lo - g * lo))
    return out


def solve(demand: list[float], avail: list[int], price: list[float], *, q_min: float, q_max: float, tank_m3: float,
          step: float, start_frac: float = 0.5, max_switches: int = 2, min_trains: int = 1,
          n_before: int | None = None, avail_before: int | None = None, peak: list[bool] | None = None,
          tie_break: bool = False, plan: bool = True) -> dict | None:
    """Exact minimum of sum(price_h * x_h) for the grid problem in the module docstring. None if infeasible.

    demand: m3 each hour that must leave the tank; avail: trains that may run each hour; price: ILS per m3 each hour.
    n_before / avail_before: trains running and available in the hour before the first one (for counting stops).
    tie_break: among plans of equal cost prefer no production above demand in `peak` hours, then the evenest flow.
    plan=False returns the cost only (no walk back), for the many days of the yearly estimate."""
    H = len(demand)
    K = max(0, int(round(tank_m3 / step))) if step > 0 and tank_m3 > 0 else 0
    k0 = int(round(start_frac * K))
    S = max(0, int(max_switches))
    nb = avail[0] if n_before is None else int(n_before)
    ab = nb if avail_before is None else int(avail_before)
    wins = []                                         # the tank steps each number of trains allows, hour by hour
    for h in range(H):
        av = int(avail[h])
        w = {n: x for n in range(min(min_trains, av), av + 1)
             if (x := _window(n, float(demand[h]), q_min, q_max, step, K)) is not None}
        if not w:
            return None
        wins.append(w)
    n_lo = min([nb] + [min(w) for w in wins])
    NM = max([nb] + [max(w) for w in wins]) - n_lo + 1
    C = NM * (S + 1)
    # the levels each hour boundary can hold at all: reachable from the start and able to get back to it by the end
    lo, hi = [k0] * (H + 1), [k0] * (H + 1)
    for h in range(H):
        lo[h + 1] = max(0, lo[h] + min(a for a, _ in wins[h].values()))
        hi[h + 1] = min(K, hi[h] + max(b for _, b in wins[h].values()))
    blo = bhi = k0
    for h in range(H, -1, -1):
        if h < H:
            blo = max(0, blo - max(b for _, b in wins[h].values()))
            bhi = min(K, bhi - min(a for a, _ in wins[h].values()))
        lo[h], hi[h] = max(lo[h], blo), min(hi[h], bhi)
        if lo[h] > hi[h]:
            return None
    V = np.full((1, NM, S + 1), np.inf)
    V[0, nb - n_lo, 0] = 0.0
    hist = []
    prev_av = ab
    for h in range(H):
        av, c = int(avail[h]), float(price[h])
        pk = bool(tie_break and peak is not None and peak[h])
        L0, L1, n0, n1 = lo[h], lo[h + 1], hi[h] - lo[h] + 1, hi[h + 1] - lo[h + 1] + 1
        kk0 = (np.arange(L0, L0 + n0, dtype=float) - k0)[:, None]   # centred, to keep the tilted values small
        kk1 = (np.arange(L1, L1 + n1, dtype=float) - k0)[:, None]
        Vf = V.reshape(n0, C)
        nV = np.full((n1, NM, S + 1), np.inf)
        for n, (a, b) in wins[h].items():
            a, b = max(a, L1 - (L0 + n0 - 1)), min(b, L1 + n1 - 1 - L0)
            if a > b:
                continue
            M = None
            # cost of moving j steps: c*step*j + penalty(j) (c*d is the same for every plan and is added at the end)
            for ja, jb, g, p0 in _pieces(a, b, step, pk, tie_break):
                t = c * step + g
                m = _winmin(Vf - t * kk0, L0, L1, n1, ja, jb) + (t * kk1 + p0)
                M = m if M is None else np.minimum(M, m)
            M = M.reshape(n1, NM, S + 1)
            i = n - n_lo
            nV[:, i, :] = np.minimum(nV[:, i, :], M[:, i, :])
            for ip in range(NM):
                if ip == i:
                    continue
                if av == prev_av:                    # a voluntary stop or start uses one of the allowed changes
                    if S:
                        nV[:, i, 1:] = np.minimum(nV[:, i, 1:], M[:, ip, :-1])
                else:                                # a change forced by availability (CIP) is free
                    nV[:, i, :] = np.minimum(nV[:, i, :], M[:, ip, :])
        if plan:
            hist.append((V, prev_av, c, pk))
        V = nV
        prev_av = av
    end = V[0]                                       # the last boundary holds only the start level
    if not np.isfinite(end).any():
        return None
    if not plan:
        return {"cost": float(end.min()) + sum(float(p) * float(x) for p, x in zip(price, demand)), "tank_m3": K * step}
    i, s = (int(v) for v in np.unravel_index(int(np.argmin(end)), end.shape))
    n, k = i + n_lo, k0
    xs, ns, lv = [0.0] * H, [0] * H, [0.0] * H
    for h in range(H - 1, -1, -1):                   # walk back: which source gave each state its value
        Vp, pav, c, pk = hist[h]
        a, b = wins[h][n]
        js = np.arange(a, b + 1)
        ks = k - js
        ok = (ks >= lo[h]) & (ks <= hi[h])
        js, ks = js[ok], ks[ok]
        cj = c * step * js + (_pen(js * step, pk) if tie_break else 0.0)
        cands = [(n, s)]
        for npv in range(n_lo, n_lo + NM):
            if npv != n:
                if int(avail[h]) == pav:
                    if s >= 1:
                        cands.append((npv, s - 1))
                else:
                    cands.append((npv, s))
        best_v, best = np.inf, None
        for npv, sp in cands:
            vals = Vp[ks - lo[h], npv - n_lo, sp] + cj
            if not len(vals):
                continue
            r = int(np.argmin(vals))
            if vals[r] < best_v:
                best_v, best = float(vals[r]), (int(js[r]), npv, sp)
        if best is None:
            raise RuntimeError("back-track lost the path")
        j, npv, sp = best
        xs[h], ns[h], lv[h] = float(demand[h]) + j * step, n, k * step
        k, n, s = k - j, npv, sp
    return {"cost": sum(p * x for p, x in zip(price, xs)), "x": xs, "n": ns, "level_after": lv,
            "start_level": k0 * step, "switches": count_switches(ns, avail, nb, ab), "tank_m3": K * step}


def count_switches(n: list[int], avail: list[int], n_before: int, avail_before: int) -> int:
    """Voluntary stops and starts: a change in trains running while the number of trains available did not change."""
    out, pn, pa = 0, n_before, avail_before
    for x, a in zip(n, avail):
        out += int(x != pn and a == pa)
        pn, pa = x, a
    return out


def full_days(con) -> list[str]:
    """Dates with every hour of every train in the historian (the first and the last day are usually partial)."""
    nt = len(config.TRAINS)
    return [r["d"] for r in rows(con, "SELECT substr(ts,1,10) d, COUNT(DISTINCT ts) h, COUNT(*) c FROM readings "
                                      "GROUP BY d ORDER BY d") if r["h"] == 24 and r["c"] == 24 * nt]


def day_inputs(con, day: str) -> dict:
    """Hourly production, energy and trains in service of one day, plus the hour before it."""
    d0 = datetime.fromisoformat(day)
    before = (d0 - timedelta(hours=1)).isoformat(timespec="minutes")
    last = (d0 + timedelta(hours=23)).isoformat(timespec="minutes")
    by: dict[str, list[dict]] = {}
    for r in rows(con, "SELECT ts, status, perm_flow, power_kw FROM readings WHERE ts>=? AND ts<=? ORDER BY ts",
                  (before, last)):
        by.setdefault(r["ts"], []).append(r)
    hours = []
    for h in range(24):
        ts = (d0 + timedelta(hours=h)).isoformat(timespec="minutes")
        run = [r for r in by.get(ts, []) if r["status"] == "RUN"]
        hours.append({"ts": ts, "h": h, "m3": sum(r["perm_flow"] for r in run), "kwh": sum(r["power_kw"] for r in run),
                      "n": len(run)})
    nb = sum(1 for r in by[before] if r["status"] == "RUN") if before in by else hours[0]["n"]
    m3, kwh = sum(h["m3"] for h in hours), sum(h["kwh"] for h in hours)
    return {"day": day, "hours": hours, "n_before": nb, "m3": m3, "kwh": kwh, "sec": kwh / m3 if m3 else None}


def day_rates(day: str, level: str = "hv", sched: dict | None = None) -> list[dict] | None:
    sc = sched or tariff.schedule(level)
    if not sc:
        return None
    d0 = datetime.fromisoformat(day)
    return [tariff.rate_at(d0 + timedelta(hours=h), sched=sc) for h in range(24)]


def _limits(prm: dict, **over) -> dict:
    sp = prm["schedule"]
    return {"q_min": sp["train_flow_min_frac"] * DESIGN_PERM,
            "q_max": float(over.get("max_flow_frac", sp["train_flow_max_frac"])) * DESIGN_PERM,
            "tank_m3": float(over.get("tank_m3", sp["tank_usable_m3"])),
            "step": float(over.get("step", sp["tank_step_m3"])),
            "start_frac": float(sp["tank_start_frac"]),
            "max_switches": int(over.get("max_switches", sp["max_switches_per_day"])),
            "min_trains": int(sp["min_trains_in_service"])}


def _solve_day(inp: dict, rates: list[dict], lim: dict, tie_break: bool = False, plan: bool = True) -> dict | None:
    hrs = inp["hours"]
    return solve([h["m3"] for h in hrs], [h["n"] for h in hrs], [inp["sec"] * r["ils_kwh"] for r in rates],
                 n_before=inp["n_before"], avail_before=inp["n_before"], peak=[r["block"] == "peak" for r in rates],
                 tie_break=tie_break, plan=plan, **lim)


def _model_actual(inp: dict, rates: list[dict]) -> float:
    return sum(h["m3"] * inp["sec"] * r["ils_kwh"] for h, r in zip(inp["hours"], rates))


def _flat(rates: list[dict]) -> bool:
    return len({r["ils_kwh"] for r in rates}) == 1


def day_saving(inp: dict, rates: list[dict], prm: dict, **over) -> float | None:
    """The modelled saving of one day at the cost optimum, with some assumptions overridden. None if infeasible."""
    if _flat(rates):                 # every feasible plan costs SEC x rate x the same volume: nothing to save
        return 0.0
    sol = _solve_day(inp, rates, _limits(prm, **over), plan=False)
    if sol is None:
        return None
    s = _model_actual(inp, rates) - sol["cost"]
    return s if s > 0.5 else 0.0


def plan_day(inp: dict, rates: list[dict], prm: dict) -> dict:
    """The day as it ran against the optimised plan. Cost as it ran = measured kWh x the official rate of each hour."""
    sp, lim = prm["schedule"], _limits(prm)
    hrs = inp["hours"]
    d, av = [h["m3"] for h in hrs], [h["n"] for h in hrs]
    sec = inp["sec"]
    model_actual = _model_actual(inp, rates)
    measured = sum(h["kwh"] * r["ils_kwh"] for h, r in zip(hrs, rates))
    flat = _flat(rates)
    base = {"day": inp["day"], "sec_kwh_m3": round(sec, 3), "m3": round(inp["m3"], 1), "kwh": round(inp["kwh"]),
            "season": rates[0]["season"], "season_he": rates[0]["season_he"], "day_type": rates[0]["day_type"],
            "day_type_he": DAY_HE[rates[0]["day_type"]], "flat_tariff": flat,
            "peak_hours": sum(1 for r in rates if r["block"] == "peak"),
            "measured_ils": round(measured, 2), "model_actual_ils": round(model_actual, 2),
            "avg_m3h": round(inp["m3"] / 24, 1),
            "avg_pct_of_design": round(100 * inp["m3"] / 24 / (DESIGN_PERM * len(config.TRAINS)), 1),
            "q_max_m3h": round(lim["q_max"], 1), "step_m3": lim["step"]}
    label = f"{_dmy(inp['day'])} ({DAY_HE[base['day_type']]}, {base['season_he']})"
    sol, tie = None, False
    if not flat:
        sol = _solve_day(inp, rates, lim)
        if sol is None:  # the actual schedule is always feasible unless an hour breaks the flow limits
            return base | {"status": "infeasible", "plan_ils": None, "saving_ils": None, "saving_pct": None,
                           "statement": f"ב-{label} המודל לא מצא תוכנית אפשרית: הייצור בפועל בשעה מסוימת מחוץ "
                                        "לגבולות הספיקה שהונחו."}
        if sp.get("tie_break", True):
            tb = _solve_day(inp, rates, lim, tie_break=True)
            if tb is not None and tb["cost"] <= sol["cost"] + 1e-6:   # the same cost, or the plain optimum stays
                sol, tie = tb, True
    saving = model_actual - sol["cost"] if sol else 0.0
    moved = sol is not None and saving > 0.5
    if not moved:  # nothing worth moving: the plan is the actual schedule itself
        k0 = lim["start_frac"] * lim["tank_m3"]
        sol = {"cost": model_actual, "x": list(d), "n": list(av), "level_after": [k0] * 24, "start_level": k0,
               "switches": 0, "tank_m3": lim["tank_m3"]}
        saving = 0.0
    pct = 100 * saving / measured if measured else 0.0
    status = "no_move" if not moved else "near_optimal" if pct < sp["near_optimal_pct"] else "saving"
    hours = [{"ts": h["ts"], "h": h["h"], "actual_m3": round(h["m3"], 1), "plan_m3": round(x, 1), "n_actual": h["n"],
              "n_plan": n, "tank_m3": round(lv, 1), "rate_ils_kwh": r["ils_kwh"], "block": r["block"]}
             for h, r, x, n, lv in zip(hrs, rates, sol["x"], sol["n"], sol["level_after"])]
    peak_a = sum(a for a, r in zip(d, rates) if r["block"] == "peak")
    peak_p = sum(x for x, r in zip(sol["x"], rates) if r["block"] == "peak")
    shifted = peak_a - peak_p          # the reduction of peak-hour production: the same number everywhere
    out = base | {"status": status, "plan_ils": round(measured - saving, 2), "saving_ils": round(saving, 2),
                  "saving_pct": round(pct, 2), "shifted_m3": round(shifted), "peak_actual_m3": round(peak_a),
                  "peak_plan_m3": round(peak_a) - round(shifted), "switches": sol["switches"],
                  "tank_start_m3": sol["start_level"],
                  "tank_min_m3": round(min([sol["start_level"]] + sol["level_after"]), 1),
                  "tank_max_m3": round(max([sol["start_level"]] + sol["level_after"]), 1), "hours": hours,
                  "plan_m3": round(sum(sol["x"]), 1), "tie_break": tie,
                  "peak_over_demand_m3": round(sum(max(0.0, x - a) for x, a, r in zip(sol["x"], d, rates)
                                                   if r["block"] == "peak"), 1)}
    if status == "no_move":
        why = ("התעריף שטוח כל היום, בלי שעות פסגה, ולכן להזיז ייצור לא משנה את העלות" if flat
               else "אין במודל מקום להזיז ייצור (גודל המיכל או גבולות הספיקה)")
        out["statement"] = f"ב-{label} העלות בפועל {_ils(measured)}, ואין חיסכון להציע: {why}."
    elif status == "near_optimal":
        out["statement"] = (f"ב-{label} העלות בפועל {_ils(measured)}, וכבר קרובה לאופטימום של המודל: החיסכון האפשרי "
                            f"{_ils(saving)}, {_l(_f(pct, 2) + '%')} בלבד. הפער בין פסגה לשפל ביום הזה קטן מכדי שיהיה "
                            "שווה לשנות.")
    else:
        out["statement"] = (f"ב-{label} העלות בפועל {_ils(measured)}. לפי המודל, אותה כמות מים הייתה עולה "
                            f"{_ils(measured - saving)}: חיסכון של {_ils(saving)}, {_l(_f(pct, 1) + '%')}, בהורדת "
                            f"{_l(_f(shifted) + ' m³')} מהייצור ב-{base['peak_hours']} שעות הפסגה. החיסכון מחושב במודל, "
                            "עם האנרגיה הממוצעת לקוב של אותו יום.")
    return out


def sensitivity(inp: dict, rates: list[dict], prm: dict) -> dict | None:
    """What drives the saving of one day: the assumed maximum flow per train, the tank, the stops, the grid."""
    if _flat(rates):
        return None
    sp = prm["schedule"]
    r = lambda v: None if v is None else round(v)  # noqa: E731
    base = day_saving(inp, rates, prm)
    fl = [{"frac": f, "m3h": round(f * DESIGN_PERM, 1), "assumed": abs(f - sp["train_flow_max_frac"]) < 1e-9,
           "saving": r(base if abs(f - sp["train_flow_max_frac"]) < 1e-9 else day_saving(inp, rates, prm, max_flow_frac=f))}
          for f in sp["sensitivity_max_flow_fracs"]]
    tk = [{"factor": x, "m3": round(sp["tank_usable_m3"] * x), "saving": r(day_saving(inp, rates, prm, tank_m3=sp["tank_usable_m3"] * x))}
          for x in sp["sensitivity_tank_factors"]]
    g = sp.get("grid_check_step_m3")
    fine = day_saving(inp, rates, prm, step=g) if g else None
    return {"base": r(base), "max_flow": fl, "tank": tk, "no_switches": r(day_saving(inp, rates, prm, max_switches=0)),
            "grid": {"step": sp["tank_step_m3"], "fine_step": g, "fine_saving": r(fine),
                     "gap_pct": round(100 * (fine - base) / fine, 1) if fine and base is not None and fine > 0 else None}}


def _segments(p: dict) -> list[dict]:
    """The plan as runs of consecutive hours with the same trains in service and the same direction against actual."""
    segs: list[dict] = []
    for h in p["hours"]:
        diff = h["plan_m3"] - h["actual_m3"]
        way = "fill" if diff > 0.5 else "draw" if diff < -0.5 else "same"
        if segs and segs[-1]["n"] == h["n_plan"] and segs[-1]["way"] == way:
            segs[-1]["to"] = h["h"]
            segs[-1]["m3"].append(h["plan_m3"])
        else:
            segs.append({"from": h["h"], "to": h["h"], "n": h["n_plan"], "way": way, "m3": [h["plan_m3"]]})
    for s in segs:
        s["avg_m3h"] = round(statistics.mean(s["m3"]), 1)
        s["per_train_m3h"] = round(s["avg_m3h"] / s["n"], 1) if s["n"] else 0.0
        del s["m3"]
    return segs


def _segments_text(segs: list[dict]) -> str:
    way = {"fill": "מעל הביקוש, ממלא את המיכל", "draw": "מתחת לביקוש, מהמיכל", "same": "כמו בפועל"}
    trains = {0: "בלי קווים", 1: "קו אחד", 2: "שני קווים"}
    return "; ".join(f"{s['from']:02d}:00-{s['to'] + 1:02d}:00 {trains.get(s['n'], str(s['n']) + ' קווים')}, "
                     f"{_l(_f(s['per_train_m3h']) + ' m³/h')} לקו ({way[s['way']]})" for s in segs)


# ---------------------------------------------------------------- tariff patterns and the yearly estimate
def _types_he(types) -> str:
    t = sorted(types, key=list(DAY_HE).index)
    if len(t) == 3:
        return "כל הימים"
    if t == ["weekday"]:
        return "ימי חול (א'-ה')"
    if t == ["friday_and_holiday_eve", "saturday_and_holiday"]:
        return "שישי ושבת"
    return ", ".join(DAY_HE[x] for x in t)


def year_patterns(year: int, sc: dict) -> dict[tuple, dict]:
    """Every distinct 24-hour rate vector of the calendar year, with its season, day types and number of days."""
    return _cached(("yp", year, _mtime(tariff.PATH), sc.get("level_he")), lambda: _year_patterns(year, sc))


def _year_patterns(year: int, sc: dict) -> dict[tuple, dict]:
    pats: dict[tuple, dict] = {}
    d = date(year, 1, 1)
    while d.year == year:
        rs = [tariff.rate_at(datetime(d.year, d.month, d.day, h), sched=sc) for h in range(24)]
        p = pats.setdefault(tuple(r["ils_kwh"] for r in rs), {"season": rs[0]["season"], "season_he": rs[0]["season_he"],
                                                              "days": 0, "types": set(),
                                                              "peak_hours": sum(1 for r in rs if r["block"] == "peak")})
        p["days"] += 1
        p["types"].add(rs[0]["day_type"])
        d += timedelta(days=1)
    for key, p in pats.items():
        types = sorted(p["types"], key=list(DAY_HE).index)
        p["types"] = types
        p["key"] = f"{p['season']}:{'+'.join(types)}"
        p["types_he"] = _types_he(types)
        p["label_he"] = f"{p['types_he']} {SEASON_IN[p['season']]}"
        p["flat"] = len(set(key)) == 1
    return pats


def annual(days: list[str], prm: dict, year: int, sc: dict, saving_of) -> dict:
    """ESTIMATE of a year: per tariff pattern, the mean modelled saving of the history days of that pattern, times its
    days in `year`, at each assumed maximum flow. A pattern without a history day gets no number and no share."""
    sp = prm["schedule"]
    fr = list(sp["sensitivity_max_flow_fracs"])
    min_days = int(sp.get("annual_min_hist_days", 1))
    pats = year_patterns(year, sc)
    hist: dict[tuple, list[str]] = {}
    for dd in days:
        hist.setdefault(tuple(r["ils_kwh"] for r in day_rates(dd, sched=sc)), []).append(dd)
    out, tot, covered_days = [], [0.0] * len(fr), 0
    for key, p in pats.items():
        hd = hist.get(key, [])
        row = {k: p[k] for k in ("key", "season", "season_he", "types_he", "label_he", "days", "flat", "peak_hours")}
        row["hist_days"] = len(hd)
        if p["flat"]:
            row |= {"per_day": [0] * len(fr), "per_year": [0] * len(fr), "missing": None}
        elif not hd:
            row |= {"per_day": None, "per_year": None,
                    "missing": "אין יום חורף בהיסטוריה" if p["season"] == "winter" else "אין בהיסטוריה יום מהסוג הזה"}
        elif len(hd) < min_days:
            row |= {"per_day": None, "per_year": None,
                    "missing": (f"רק {_days_he(len(hd))} מהסוג הזה בהיסטוריה, פחות מ-{min_days}: מעט מדי כדי להעריך "
                                f"{p['days']} ימים בשנה")}
        else:
            per_day = []
            for f in fr:
                vals = [v for v in (saving_of(dd, f) for dd in hd) if v is not None]
                per_day.append(statistics.mean(vals) if vals else 0.0)
            row |= {"per_day": [round(v) for v in per_day], "per_year": [round(v * p["days"]) for v in per_day],
                    "missing": None}
        if row["missing"] is None:
            covered_days += p["days"]
            for i in range(len(fr)):
                tot[i] += row["per_year"][i]
        out.append(row)
    out.sort(key=lambda x: (x["missing"] is not None, x["flat"], -(x["per_year"] or [0])[-1]))
    lo, hi = _k(min(tot)), _k(max(tot))
    cov = [x for x in out if x["missing"] is None and not x["flat"]]
    miss = [x for x in out if x["missing"] is not None]
    flat_days = sum(x["days"] for x in out if x["flat"])
    covered_he = "; ".join(f"{x['label_he']} ({_days_he(x['hist_days'])} בהיסטוריה)" for x in cov)
    if flat_days:
        covered_he += f"; ימים בלי שעות פסגה ({flat_days} ימים בשנה, חיסכון אפס בכל מקרה)"
    missing_he = "; ".join(f"{x['label_he']}: {x['missing']}" for x in miss)
    fr_he = " עד ".join(_l(_f(100 * f) + "%") for f in fr)
    text = (f"{_ils(lo)}-{_ils(hi)} בשנה, בספיקה מרבית של {fr_he} מספיקת התכנון. מכסה {covered_days} מתוך "
            f"{sum(x['days'] for x in out)} ימי השנה: {covered_he}."
            + (f" לא כלול: {missing_he}, ולכן ההערכה חסרה את הימים האלה." if miss else ""))
    return {"year": year, "fracs": fr, "flows_m3h": [round(f * DESIGN_PERM, 1) for f in fr], "patterns": out,
            "range_ils": [lo, hi], "covered_days": covered_days, "covered_he": covered_he, "missing_he": missing_he,
            "label": ANNUAL_LABEL, "text": text, "min_hist_days": min_days,
            "method": (f"לכל סוג יום בשנת {year} (עונה וסוג יום לפי לוח 5.1-1): ממוצע החיסכון במודל בימים מאותו סוג "
                       "שיש בהיסטוריה, כפול מספר הימים מהסוג הזה בשנה, פעם בכל ספיקה מרבית. סוג יום עם פחות מ-"
                       f"{min_days} ימים בהיסטוריה לא מקבל מספר ולא נכנס לסכום. ימים בלי שעות פסגה תורמים אפס. "
                       "מעוגל לאלפים.")}


def _cached(key, fn):
    with _lock:
        if key in _cache:
            return _cache[key]
    val = fn()
    with _lock:
        if len(_cache) > 2000:
            _cache.clear()
        _cache[key] = val
    return val


def overview(con, day: str | None = None) -> dict:
    prm = params()
    sp = prm["schedule"]
    level = prm.get("tariff_level", "hv")
    sc = tariff.schedule(level)
    if not sc:
        return {"available": False, "missing": "קובץ התעריף הרשמי (data/real/il_tou_tariff.json) לא נמצא או לא תקין, "
                                               "ולכן אי אפשר לתמחר שעות ולחפש תוכנית זולה יותר."}
    days = full_days(con)
    if not days:
        return {"available": False, "missing": "אין ב-Historian אף יום מלא (24 שעות של שני הקווים), ולכן אין יום לבדוק."}
    day = day or days[-1]
    if day not in days:
        raise KeyError(day)
    mk = (_db_key(con), _mtime(PARAMS_PATH), _mtime(tariff.PATH))

    def inp_of(dd: str) -> dict:
        return _cached(("inp",) + mk + (dd,), lambda: day_inputs(con, dd))

    def one(dd: str) -> dict:
        return _cached(("day",) + mk + (dd,), lambda: plan_day(inp_of(dd), day_rates(dd, sched=sc), prm))

    def saving_of(dd: str, frac: float) -> float | None:
        return _cached(("sv",) + mk + (dd, frac),
                       lambda: day_saving(inp_of(dd), day_rates(dd, sched=sc), prm, max_flow_frac=frac))

    chosen = one(day)
    sens = _cached(("sens",) + mk + (day,), lambda: sensitivity(inp_of(day), day_rates(day, sched=sc), prm))
    last = days[-int(sp["days"]):]
    week = [one(dd) for dd in last]
    ann = annual(days, prm, int(days[-1][:4]), sc, saving_of)
    key = tuple(r["ils_kwh"] for r in day_rates(day, sched=sc))
    pats = year_patterns(int(day[:4]), sc)
    pat = pats.get(key) or year_patterns(int(days[-1][:4]), sc).get(key)
    pat_row = next((x for x in ann["patterns"] if pat and x["key"] == pat["key"]), None)
    pattern = None if not pat else {"key": pat["key"], "ref": f"schedule:{pat['key']}", "label_he": pat["label_he"],
                                    "hist_days": pat_row["hist_days"] if pat_row else None,
                                    "per_day": pat_row["per_day"] if pat_row else None}
    wk = {"days": [{k: w[k] for k in ("day", "season_he", "day_type_he", "status", "measured_ils", "plan_ils",
                                       "saving_ils", "saving_pct", "shifted_m3", "peak_hours", "switches", "m3")}
                   for w in week]}
    wk["measured_ils"] = round(sum(w["measured_ils"] for w in week), 2)
    wk["saving_ils"] = round(sum(w["saving_ils"] or 0 for w in week), 2)
    wk["saving_pct"] = round(100 * wk["saving_ils"] / wk["measured_ils"], 2) if wk["measured_ils"] else None
    wk["near_optimal_days"] = sum(1 for w in week if w["status"] in ("near_optimal", "no_move"))
    choices = []
    for dd in days:
        rs = day_rates(dd, sched=sc)
        choices.append({"d": dd, "season_he": rs[0]["season_he"], "day_type_he": DAY_HE[rs[0]["day_type"]],
                        "has_peak": any(r["block"] == "peak" for r in rs)})
    lim = _limits(prm)
    grid = (sens or {}).get("grid") or {}
    grid_he = (f" על אותו יום, בצעדים של {_l(_f(grid['fine_step'], 2) + ' m³')} החיסכון {_ils(grid['fine_saving'])}, "
               f"{_l(_f(grid['gap_pct'], 1) + '%')} יותר: זה המחיר של הרשת." if grid.get("gap_pct") is not None else "")
    mech = (f"החיסכון בא משני דברים: הרצת הקווים מעל ספיקת התכנון בשעות הזולות, עד הספיקה המרבית שהונחה "
            f"({_l(_f(lim['q_max']) + ' m³/h')} לקו, {_l(_f(100 * sp['train_flow_max_frac']) + '%')} מ-"
            f"{_l(_f(DESIGN_PERM) + ' m³/h')}), והורדת קו בשעות הפסגה. הביקוש הממוצע ביום הזה "
            f"{_l(_f(chosen['avg_m3h']) + ' m³/h')}, {_l(_f(chosen['avg_pct_of_design']) + '%')} מספיקת התכנון של שני "
            "הקווים, ולכן בלי ספיקה מעל התכנון כמעט אין מה להזיז. את הספיקה המרבית המותרת צריך לקבל מיצרן "
            "הממברנות והמשאבות, לא מההנחה כאן.")
    return {
        "available": True, "as_of": latest_ts(con), "day": day, "day_plan": chosen, "segments": _segments(chosen),
        "sensitivity": sens, "mechanism": mech, "week": wk, "annual": ann, "pattern": pattern, "choices": choices,
        "assumptions": {
            "tank_usable_m3": sp["tank_usable_m3"], "tank_start_m3": lim["start_frac"] * sp["tank_usable_m3"],
            "tank_step_m3": sp["tank_step_m3"], "design_perm_m3h": DESIGN_PERM,
            "q_min_m3h": lim["q_min"], "q_max_m3h": lim["q_max"], "q_max_frac": sp["train_flow_max_frac"],
            "min_trains": lim["min_trains"], "max_switches": lim["max_switches"],
            "near_optimal_pct": sp["near_optimal_pct"], "note": prm.get("_note", "")},
        "tariff": {"level_he": sc["level_he"], "rates": {tariff.SEASON_HE[s]: v for s, v in sc["rates"].items()},
                   **{k: v for k, v in tariff.summary().items() if k in ("source", "updated", "not_included")}},
        "ignores": [
            "איכות המים: מעבר מלחים ובורון משתנים עם השטף. בספיקה גבוהה יותר המים פחות טובים, והמודל לא בודק את זה.",
            "עומס על הממברנות מעצירות, הפעלות ושינויי שטף, והשפעתו על ההתלכלכות ועל תדירות הניקוי.",
            "אנרגיה לקוב קבועה לאורך היום (הממוצע שנמדד באותו יום). בפועל בשטף גבוה הלחץ והאנרגיה לקוב עולים, "
            "ולכן החיסכון האמיתי נמוך מהמחושב.",
            "רכיב הקיבולת בחשבון החשמל, מע\"מ, וחגים (נספרו כימים רגילים).",
            "ביקוש: המתקן המדומה לא מודד ביקוש, ולכן הביקוש של כל שעה הוא מה שיוצר בה. המיכל, גבולות הספיקה ומגבלת העצירות הם הנחות לדוגמה.",
            "זמני ההפעלה של קו (שטיפה, ייצוב), מגבלות רשת וחוזה אספקה, וזמינות כוח אדם במשמרת.",
        ],
        "method": ("לכל יום: מזעור של סכום הייצור × אנרגיה לקוב × התעריף הרשמי של כל שעה, באותה כמות יומית, בגבולות הספיקה, "
                   "המיכל ומגבלת העצירות. תכנון דינמי על רמת המיכל: אופטימום של הבעיה עם צעדי מיכל של "
                   f"{_l(_f(sp['tank_step_m3'], 0 if float(sp['tank_step_m3']).is_integer() else 2) + ' m³')}, נבדק מול "
                   f"חיפוש ממצה במקרים קטנים.{grid_he} בין תוכניות שעולות אותו דבר נבחרת זו שלא מייצרת מעל הביקוש "
                   "בשעות הפסגה, ואחריה זו עם הספיקה האחידה ביותר. עלות בפועל: האנרגיה שנמדדה בכל שעה כפול התעריף "
                   "של אותה שעה. החיסכון מחושב במודל עם האנרגיה הממוצעת לקוב של אותו יום, והתוכנית מוצגת כעלות "
                   "בפועל פחות החיסכון."),
        "label": "אופטימיזציה על מודל עם הנחות. לא אסטרטגיית בקרה מוכנה, ושום דבר לא נשלח לבקר.",
    }


def proposal(con, day: str | None = None) -> dict:
    """An operating pattern for a tariff pattern (season x day type), with one history day as the example.
    A request for the approvals center; nothing is applied to the plant."""
    ov = overview(con, day)
    if not ov.get("available"):
        raise ValueError(ov.get("missing") or "אין נתונים")
    p, a, an, pat, sens = ov["day_plan"], ov["assumptions"], ov["annual"], ov["pattern"], ov["sensitivity"] or {}
    if p["status"] != "saving" or not pat:
        raise ValueError(p.get("statement") or "אין חיסכון להציע ביום הזה")
    lo, hi = an["range_ils"]
    title = f"דפוס הפעלה ל{pat['label_he']}: פחות ייצור בשעות הפסגה, מיכל שמתמלא בשעות השפל"
    fr = an["fracs"]
    per_day = pat.get("per_day") or []
    fl = "; ".join(f"ספיקה מרבית {_l(_f(100 * x['frac']) + '%')}: {_ils(x['saving']) if x['saving'] is not None else 'אין פתרון'}"
                   for x in sens.get("max_flow", []))
    tk = "; ".join(f"מיכל {_l(_f(x['m3']) + ' m³')}: {_ils(x['saving']) if x['saving'] is not None else 'אין פתרון'}"
                   for x in sens.get("tank", []))
    ev = [
        f"יום לדוגמה {_dmy(p['day'])} ({p['day_type_he']}, {p['season_he']}): עלות בפועל {_ils(p['measured_ils'])} "
        f"(האנרגיה שנמדדה × התעריף של כל שעה), לפי המודל {_ils(p['plan_ils'])}, חיסכון {_ils(p['saving_ils'])} "
        f"({_l(_f(p['saving_pct'], 1) + '%')}). אותה כמות: {_l(_f(p['m3']) + ' m³')}",
        f"ייצור בשעות הפסגה ביום לדוגמה: {_l(_f(p['peak_actual_m3']) + ' m³')} בפועל, {_l(_f(p['peak_plan_m3']) + ' m³')} "
        f"בתוכנית, ירידה של {_l(_f(p['shifted_m3']) + ' m³')}",
        (f"{_days_he(pat['hist_days'])} מהסוג הזה בהיסטוריה: חיסכון ממוצע במודל "
         + ", ".join(f"{_ils(v)} ביום בספיקה מרבית של {_l(_f(100 * f) + '%')}" for f, v in zip(fr, per_day))
         if per_day else f"{_days_he(pat['hist_days'] or 0)} מהסוג הזה בהיסטוריה: מעט מדי לממוצע של הסוג הזה, ולכן "
                         "הוא לא בהערכה השנתית"),
        f"תעריף: לוח 5.2-1 הרשמי, {ov['tariff']['level_he']}, כל שעה בתעריף שלה. רכיב האנרגיה בלבד",
        f"אנרגיה לקוב של היום לדוגמה, מה-Historian: {_l(_f(p['sec_kwh_m3'], 3) + ' kWh/m³')}. החיסכון מחושב עם הממוצע הזה",
        f"הנחות לדוגמה: מיכל {_l(_f(a['tank_usable_m3']) + ' m³')}, ספיקה לקו {_l(_f(a['q_min_m3h']) + '-' + _f(a['q_max_m3h']) + ' m³/h')}, "
        f"לפחות {a['min_trains']} קו בפעולה, עד {a['max_switches']} עצירות והפעלות ביום. המיכל בתוכנית בין "
        f"{_l(_f(p['tank_min_m3']) + ' m³')} ל-{_l(_f(p['tank_max_m3']) + ' m³')}",
        f"רגישות ביום לדוגמה: {fl}; {tk}; בלי עצירת קו: "
        f"{_ils(sens['no_switches']) if sens.get('no_switches') is not None else 'אין פתרון'}. "
        "החיסכון תלוי בעיקר בספיקה המרבית לקו, ואותה צריך לקבל מהיצרן",
        f"הערכה שנתית ({an['label']}): {an['text']}",
        f"אופטימום של הבעיה עם צעדי מיכל של {_l(_f(a['tank_step_m3']) + ' m³')}",
    ]
    request = (f"{title}. לפי היום לדוגמה {_dmy(p['day'])}: {_segments_text(ov['segments'])}. "
               f"הבקשה היא לבדוק את הדפוס מול המגבלות האמיתיות של המתקן (ספיקה מרבית לקו מהיצרן, מיכל, איכות מים) "
               f"ולהחליט על פיילוט ידני בימים מהסוג הזה ({pat['label_he']}). "
               "המודל לא בודק איכות מים ועומס על הממברנות, ומניח מיכל וספיקה מרבית לדוגמה.")
    return {
        "kind": "schedule", "ref": pat["ref"], "title": title, "request": request, "evidence": ev, "risk": "בינוני",
        "affected": ["קו A", "קו B", "מיכל מים מותפלים (הנחה)", "חשבון החשמל"],
        "action": ("אחרי אישור: מהנדס התפעול בודק את הדפוס מול המגבלות האמיתיות ומתכנן פיילוט ידני בימים מהסוג הזה. "
                   "ה-Hub לא כותב לבקר ולא משנה ספיקה."),
        "day": p["day"], "pattern": pat, "saving_ils": p["saving_ils"], "saving_pct": p["saving_pct"],
        "shifted_m3": p["shifted_m3"], "annual_range_ils": [lo, hi], "annual_label": an["label"],
        "segments": ov["segments"],
    }


# ============================================================== part 2: the trend forecast
def daily_signal(con, train: str, col: str, min_hours: int = 12) -> list[dict]:
    """Median of the running hours of each day (a day with fewer running hours is left out)."""
    if col not in SIGNAL_COLS:
        raise KeyError(col)
    by: dict[str, list[float]] = {}
    for r in rows(con, f"SELECT ts, {col} v FROM readings WHERE train=? AND status='RUN' AND {col} IS NOT NULL ORDER BY ts",
                  (train,)):
        by.setdefault(r["ts"][:10], []).append(r["v"])
    return [{"d": d, "v": round(statistics.median(v), 4), "h": len(v)} for d, v in sorted(by.items()) if len(v) >= min_hours]


def theil_sen(xs: list[float], ys: list[float], z: float = 1.96) -> dict:
    """Theil-Sen slope with the Sen (1968) confidence interval (ranks from the Mann-Kendall variance, no ties)."""
    n = len(xs)
    slopes = sorted((ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(n) for j in range(i + 1, n) if xs[j] != xs[i])
    N = len(slopes)
    med = statistics.median(slopes)
    s_stat = sum((ys[j] > ys[i]) - (ys[j] < ys[i]) for i in range(n) for j in range(i + 1, n))
    var = n * (n - 1) * (2 * n + 5) / 18
    c = z * math.sqrt(var)
    m1, m2 = (N - c) / 2, (N + c) / 2
    lo = slopes[min(N - 1, max(0, int(round(m1)) - 1))]
    hi = slopes[min(N - 1, max(0, int(round(m2))))]
    icpt = statistics.median(y - med * x for x, y in zip(xs, ys))
    return {"slope": med, "lo": lo, "hi": hi, "icpt": icpt, "S": s_stat, "var_S": var, "n": n,
            "mk_z": (s_stat - (1 if s_stat > 0 else -1 if s_stat < 0 else 0)) / math.sqrt(var) if var else 0.0}


def _pair_slope(xs: list[float], ys: list[float]) -> float:
    s = [(ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(len(xs)) for j in range(i + 1, len(xs)) if xs[j] != xs[i]]
    return statistics.median(s) if s else 0.0


def trend(pts: list[dict], fp: dict) -> dict:
    """The fit over the last window of daily medians (x = days relative to the last day), and whether the last days
    still follow it: a significant rise whose last `recent_days` rise at less than half its slope, or whose last day
    sits more than `recent_resid_sigma` robust sigmas below the line, has STOPPED, and gets no crossing date. When the
    flat days have already made the window itself not significant, the window that ended before them is checked: a
    significant rise there and flat days since is reported as stopped too, not as "no trend"."""
    win = pts[-int(fp["window_days"]):]
    if len(win) < int(fp["min_days"]):
        return {"status": "short", "n": len(win)}
    d_last = date.fromisoformat(win[-1]["d"])
    xs = [(date.fromisoformat(p["d"]) - d_last).days for p in win]
    ys = [p["v"] for p in win]
    t = theil_sen(xs, ys)
    sig = t["lo"] > 0 or t["hi"] < 0
    k = int(fp.get("recent_days", 3))
    res = [y - (t["icpt"] + t["slope"] * x) for x, y in zip(xs, ys)]
    mr = statistics.median(res)
    sigma = max(1.4826 * statistics.median(abs(r - mr) for r in res),
                float(fp.get("recent_sigma_floor_days", 0.25)) * abs(t["slope"]))
    rs = _pair_slope(xs[-k:], ys[-k:])
    frac = float(fp.get("recent_slope_frac", 0.5))
    reason, rise = None, None
    # only a rise toward the (upper) limits can stop: a falling signal is "away" whatever it does next
    if sig and t["slope"] > 0 and len(win) > k:
        if rs < frac * t["slope"]:
            reason = "slope"
        elif res[-1] < -float(fp.get("recent_resid_sigma", 3)) * sigma:
            reason = "resid"
        rise = t["slope"] if reason else None
    elif not sig and len(pts) >= len(win) + k:
        # the flat days already pulled the window's own slope to "not significant": was the window before them rising?
        prev = pts[-(len(win) + k):-k]
        d_prev = date.fromisoformat(prev[-1]["d"])
        tp = theil_sen([(date.fromisoformat(p["d"]) - d_prev).days for p in prev], [p["v"] for p in prev])
        if tp["lo"] > 0 and rs < frac * tp["slope"]:
            reason, rise = "slope", tp["slope"]
    return {"status": "ok", "n": len(win), "from": win[0]["d"], "to": win[-1]["d"], "x0": xs[0],
            "slope": t["slope"], "lo": t["lo"], "hi": t["hi"], "level": t["icpt"], "significant": sig, "mk_z": t["mk_z"],
            "recent_days": k, "recent_slope": rs, "last_resid": res[-1], "resid_sigma": sigma,
            "stalled": reason is not None, "stall_reason": reason, "rise_slope": rise, "last_v": ys[-1],
            "break_from": win[-k]["d"]}


DATED = ("range", "range_open", "line_at")


def crossing(tr: dict, limit: float, fp: dict, now_v: float | None = None) -> dict:
    """Whether and when `limit` is reached. "above" only from the measured value `now_v`; dates only from a trend
    that is significant, toward the limit and still followed by the last days. Days are exact (not rounded)."""
    hz = float(fp["max_horizon_days"])
    if now_v is not None and now_v >= limit:
        return {"status": "above"}
    if tr["status"] == "short":
        return {"status": "short"}
    if tr.get("stalled"):
        return {"status": "stalled"}
    if not tr["significant"]:
        return {"status": "no_trend"}
    gap = limit - tr["level"]
    if gap <= 0:  # the fitted line is past the limit while the measured value is not
        return {"status": "line_at", "days_lo": 0.0, "days_hi": None}
    if tr["hi"] < 0:
        return {"status": "away"}
    fast, slow = gap / tr["hi"], (gap / tr["lo"] if tr["lo"] > 0 else math.inf)
    if fast > hz:
        return {"status": "beyond", "days_lo": fast}
    if slow > hz:
        return {"status": "range_open", "days_lo": fast, "days_hi": None}
    return {"status": "range", "days_lo": fast, "days_hi": slow}


def _date_after(as_of: str, days: float) -> str:
    """The first calendar day whose median can be at the limit: x = 0 is the last day, x = 0.3 falls in the next."""
    return (date.fromisoformat(as_of) + timedelta(days=math.ceil(days - 1e-9))).isoformat()


def _statement(c: dict, tr: dict, lim: dict, sig: dict, fp: dict, as_of: str, now_v: float | None = None) -> str:
    u, dd = sig["unit"], int(sig["decimals"])
    L = _l(f"{lim['v']:g} {u}")
    nowt = _l(f"{_f(now_v, dd)} {u}") if now_v is not None else None
    now_s = f" הערך הנמדד ב-24 השעות האחרונות: {nowt}." if nowt else ""
    st = c["status"]
    if st == "above":
        return f"הערך הנמדד ב-24 השעות האחרונות, {nowt}, כבר מעל {lim['name']} ({L}). זה המצב היום, לא חיזוי."
    if st == "short":
        return f"רק {tr['n']} ימים של נתונים. צריך לפחות {fp['min_days']} ימים כדי לבדוק מגמה, ולכן אין חיזוי.{now_s}"
    slope = _l(f"{tr['slope']:+.3f} {u}")
    lo_s, hi_s = _l(f"{tr['lo']:+.3f}"), _l(f"{tr['hi']:+.3f}")
    lvl = _l(f"{_f(tr['level'], dd)} {u}")
    if st == "no_trend":
        return (f"אין מגמה מובהקת: השיפוע הוא {slope} ליום, אבל טווח ה-{_l('95%')} שלו, מ-{lo_s} עד {hi_s}, כולל אפס, "
                f"ב-{tr['n']} הימים האחרונים. לכן אין תאריך חצייה של {L}.{now_s}")
    if st == "stalled":
        up, way = True, "עלייה"
        slope = _l(f"{(tr.get('rise_slope') or tr['slope']):+.3f} {u}")
        rec = _l(f"{tr['recent_slope']:+.3f} {u}")
        if tr.get("stall_reason") == "resid":
            last_v = _l(_f(tr["last_v"], dd) + " " + u)
            gap = _l(_f(abs(tr["last_resid"]), dd) + " " + u)
            since = (f"אבל החציון של היום האחרון, {last_v}, רחוק מקו המגמה ב-{gap}, יותר מ-"
                     f"{fp.get('recent_resid_sigma', 3)} סטיות של הרעש")
        elif (tr["recent_slope"] > 0) == up and tr["recent_slope"] != 0:
            since = f"ומאז רק {rec} ליום ב-{tr['recent_days']} הימים האחרונים"
        else:
            since = f"ומאז האות כבר לא {'עולה' if up else 'יורד'}: {rec} ליום ב-{tr['recent_days']} הימים האחרונים"
        return (f"{way} מובהקת עד {_dmy(tr['break_from'])} ({slope} ליום), {since}. המגמה נעצרה בימים האחרונים: "
                f"אין חיזוי חצייה של {L}. קו ישר על {tr['n']} ימים לא מתאר אות שהקצב שלו השתנה, ולכן אין "
                f"תאריך.{now_s}")
    if st == "line_at":
        return (f"קו המגמה כבר בגובה {lvl}, מעל {L}, אבל הערך הנמדד ב-24 השעות האחרונות, {nowt}, עדיין מתחת. "
                "אם המגמה נמשכת, החצייה צפויה בימים הקרובים; אין תאריך מדויק מזה.")
    if st == "away":
        return f"יש מגמה מובהקת, אבל היא יורדת ({slope} ליום): הערך לא מתקרב ל-{L}.{now_s}"
    if st == "beyond":
        return (f"יש מגמת עלייה ({slope} ליום), אבל גם בקצה המהיר של הטווח {L} רחוק יותר מ-{fp['max_horizon_days']} ימים. "
                f"לא חוזים כל כך רחוק.{now_s}")
    if st == "range_open":
        return (f"בקצב של קו המגמה ({slope} ליום) {L} לא ייחצה לפני {_dmy(_date_after(as_of, c['days_lo']))}. הקצה "
                f"האיטי של הטווח רחוק מ-{fp['max_horizon_days']} ימים, ולכן אין תאריך עליון.{now_s}")
    d1, d2 = _dmy(_date_after(as_of, c["days_lo"])), _dmy(_date_after(as_of, c["days_hi"]))
    dates = f"ב-{d1}" if d1 == d2 else f"בין {d1} ל-{d2}"
    return (f"בקצב של קו המגמה ({slope} ליום, טווח {_l('95%')} מ-{lo_s} עד {hi_s}) הערך יגיע ל-{L} {dates}. "
            f"קו המגמה היום: {lvl}.{now_s} הטווח מכסה רק את הרעש בשיפוע, לא שינוי בקצב הבלאי.")


def backtest(pts: list[dict], limit: float, fp: dict) -> dict:
    """Stand at the end of every day, forecast with the data up to it (the same rules as today, with that day's
    median as the measured value), and compare with the first later day whose median reached the limit."""
    q = int(fp["quiet_check_days"])
    recs = []
    for i in range(len(pts)):
        tr = trend(pts[: i + 1], fp)
        c = crossing(tr, limit, fp, pts[i]["v"])
        if c["status"] == "above":
            continue
        d_i = date.fromisoformat(pts[i]["d"])
        j = next((k for k in range(i + 1, len(pts)) if pts[k]["v"] >= limit), None)
        actual = (date.fromisoformat(pts[j]["d"]) - d_i).days if j is not None else None
        remain = (date.fromisoformat(pts[-1]["d"]) - d_i).days
        r = {"as_of": pts[i]["d"], "status": c["status"], "lo": c.get("days_lo"), "hi": c.get("days_hi"), "actual": actual}
        if c["status"] in DATED:
            lo = c["days_lo"]
            hi = c["days_hi"] if c["days_hi"] is not None else (float(q) if c["status"] == "line_at" else math.inf)
            # in calendar days, as the screen states them
            lo_d, hi_d = math.ceil(lo - 1e-9), (math.ceil(hi - 1e-9) if math.isfinite(hi) else math.inf)
            if actual is not None:
                r["outcome"] = "hit" if lo_d <= actual <= hi_d else "early" if actual < lo_d else "late"
                if r["outcome"] == "hit":
                    r["width_days"] = hi_d - lo_d if math.isfinite(hi_d) else None
                else:
                    r["err_days"] = lo_d - actual if actual < lo_d else actual - hi_d
            else:
                r["outcome"] = "false_alarm" if hi_d <= remain else "open"
        elif c["status"] == "short":
            r["outcome"] = "short"
        else:
            # no date given: a miss if the limit came within q days, fine if q days passed quietly, else not known yet
            # ("open" is kept for dated forecasts only, so hit + early + late + false_alarm + open = forecasts)
            r["outcome"] = "missed" if actual is not None and actual <= q else "quiet_ok" if remain >= q else "quiet_open"
        recs.append(r)
    cnt = {k: sum(1 for r in recs if r["outcome"] == k)
           for k in ("hit", "early", "late", "false_alarm", "missed", "quiet_ok", "quiet_open", "open", "short")}
    errs = [r["err_days"] for r in recs if "err_days" in r]
    widths = [r["width_days"] for r in recs if r.get("width_days") is not None]
    first_cross = next((p["d"] for p in pts if p["v"] >= limit), None)
    first_warn = next((r["as_of"] for r in recs if r["status"] in DATED and first_cross and r["as_of"] < first_cross),
                      None)
    return {"limit": limit, "records": recs, "counts": cnt, "forecasts": sum(1 for r in recs if r["status"] in DATED),
            "scored": cnt["hit"] + cnt["early"] + cnt["late"],
            "mean_miss_err_days": round(statistics.mean(errs), 1) if errs else None,
            "mean_hit_width_days": round(statistics.mean(widths), 1) if widths else None,
            "crossed_on": first_cross,
            "warned_days_ahead": (date.fromisoformat(first_cross) - date.fromisoformat(first_warn)).days
            if first_cross and first_warn else None,
            "note": None if first_cross else NO_CROSSING_NOTE}


def measured_now(con, train: str, key: str | None) -> dict:
    """The value of the last 24 hours exactly as the maintenance screen shows it (analytics.pump_telemetry)."""
    from . import analytics
    if not key:
        return {}
    t = analytics.pump_telemetry(con, train, days=3)
    v = (t.get("now") or {}).get(key)
    return {"value": None if v is None else float(v["value"]), "zone": t.get("vib_zone") if key == "vib" else None}


def forecast(con, train: str, signal: str) -> dict:
    prm = params()
    fp = prm["forecast"]
    if train not in config.TRAINS or signal not in fp["signals"]:
        raise KeyError(f"{train}/{signal}")
    sig = fp["signals"][signal]
    pts = daily_signal(con, train, sig["col"], int(fp["min_hours_per_day"]))
    now = measured_now(con, train, sig.get("now_key"))
    now_v = now.get("value")
    if now_v is None and pts:
        now_v = pts[-1]["v"]
    src = fp.get("limits_source", "")
    base = {"train": train, "signal": signal, "name": sig["name"], "unit": sig["unit"], "decimals": sig["decimals"],
            "series": pts, "label": TREND_LABEL, "window_days": fp["window_days"], "min_days": fp["min_days"],
            "horizon_days": fp["max_horizon_days"], "window_note": fp.get("window_note", ""),
            "recent_days": fp.get("recent_days", 3), "limits_source": src, "now_v": now_v, "zone": now.get("zone"),
            "now_note": "ממוצע 24 השעות האחרונות של שעות הפעולה: אותו ערך שמסך האחזקה מציג",
            "limits_note": f"ספי האות {src}: התראה (Alarm) והפסקה (Trip).",
            "method": (f"חציון יומי של שעות הפעולה. שיפוע Theil-Sen על {fp['window_days']} הימים האחרונים, עם טווח "
                       f"{_l('95%')} לפי Sen (1968). תאריך חצייה רק כשהטווח כולו מעל אפס וכש-{fp.get('recent_days', 3)} "
                       "הימים האחרונים עדיין ממשיכים את הקו; הטווח בתאריכים הוא המרחק מקו המגמה לסף לחלק בשני קצות "
                       "טווח השיפוע. 'מעל הסף' רק לפי הערך הנמדד, לא לפי הקו. אי-הוודאות ברמה עצמה לא נכללת."),
            "basis": "האות מהמתקן המדומה: בקו A יש בלאי משאבה מתוכנן, ובקו B אין."}
    if not pts:
        return base | {"status": "no_data", "statement": "אין ימי פעולה עם מספיק שעות כדי לחשב חציון יומי.",
                       "limits": [], "next": None}
    tr = trend(pts, fp)
    as_of = pts[-1]["d"]
    limits = []
    dd = int(sig["decimals"])
    for lim in sig["limits"]:
        c = crossing(tr, float(lim["v"]), fp, now_v)
        if c.get("days_lo") is not None:
            c["date_lo"] = _date_after(as_of, c["days_lo"])
        if c.get("days_hi") is not None:
            c["date_hi"] = _date_after(as_of, c["days_hi"])
        bt = backtest(pts, float(lim["v"]), fp)
        bt["cross_note"] = None
        if bt["crossed_on"] and now_v is not None and now_v < float(lim["v"]):
            # the backtest's truth is a daily median; the measured value is a 24-hour mean: say why both can be right
            med = next(p["v"] for p in pts if p["d"] == bt["crossed_on"])
            bt["cross_note"] = (f"החציון היומי הגיע לסף ב-{_dmy(bt['crossed_on'])} ({_l(_f(med, dd) + ' ' + sig['unit'])}), "
                                f"אבל הערך הנמדד ב-24 השעות האחרונות, {_l(_f(now_v, dd) + ' ' + sig['unit'])}, מתחת לו: "
                                "האות נע סביב הסף")
        limits.append({"v": lim["v"], "name": lim["name"], **c,
                       "statement": _statement(c, tr, lim, sig, fp, as_of, now_v), "backtest": bt})
    nxt = next((x for x in limits if x["status"] != "above"), limits[-1])
    return base | {"status": tr["status"], "as_of": as_of, "trend": tr, "limits": limits, "next": nxt["v"],
                   "statement": nxt["statement"]}
