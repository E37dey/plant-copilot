"""Site B: a simulated municipal wastewater treatment plant (activated sludge). A TEACHING MODEL.

This is not ASM1 and it is not calibrated to any plant. It is a handful of mass and energy balances,
written out below, so that the Hub has a second kind of site to compare and analyse. No real plant is
described. Every value is a pure function of (hour, seed, history start, planted, control change): there is
no stored state, so the same hour always gives the same numbers and the model follows the Hub's plant clock.

Design point (chosen, example): 30,000 m3/d average dry-weather flow (1,250 m3/h), a city of roughly
150,000-200,000 people. Influent 48 mg/L NH4-N and 700 mg/L COD on average (concentrated sewage, low water
use). One aeration volume of 12,500 m3 (about 10 h at average flow), fine-bubble diffusers.

Hourly equations (h = hour of day, Q in m3/h, loads in kg/h, concentrations in mg/L):
  Inflow        Q = Q_avg * D(h) * (1 + noise) + Q_rain(t)          D = 24-value diurnal profile, mean 1
  Influent      NH4_in = 48 * (0.7 + 0.3 D(h)),  COD_in = 700 * (0.7 + 0.3 D(h)); rain water adds 3 mg/L NH4-N
                and 60 mg/L COD, plus a first-flush mass of NH4 and COD (COD = 10 x NH4-N) from the sewers in its
                first 6 hours
  Load seen     L = exponentially weighted average of Q*NH4_in/1000 over the last 18 h (time constant 6 h):
                the tank volume evens out the load; the same for the COD load
  Nitrification capacity  C(DO) = 135 * DO / (0.5 + DO)               kg N/h  (Monod switch on oxygen)
  Effluent NH4  u = min(L / C, 0.97),  NH4_bal = 0.5 * u / (1 - u)    (Monod, solved for the concentration);
                the tank mixes, so the effluent follows NH4_bal with a lag: a weighted average over the last 8 h
                (time constant 3 h)
  O2 demand     OD = 0.45 * 0.92 * COD_load + 4.57 * N_removed + 0.0015 * MLSS * V / 1000    kg O2/h
                (0.45 kg O2 per kg COD removed after sludge growth, 4.57 kg O2 per kg NH4-N nitrified,
                endogenous respiration of the biomass)
  Air needed    Air = OD / (0.0469 * (8.5 - DO_sp) / 8.5)             Nm3/h  (0.279 kg O2 in a Nm3 of air,
                28% standard transfer efficiency, alpha 0.6, saturation 8.5 mg/L). Clamped to the blowers'
                range 8,000-25,000 Nm3/h. When clamped, DO is whatever balances OD(DO) = 0.0469 Air (8.5 - DO) / 8.5
                (solved by bisection; demand minus supply rises with DO, so there is one answer).
  Blower power  P = 0.021 kWh/Nm3 * Air (adiabatic compression to ~0.6 bar, 70% wire-to-air)
  Other power   150 kW + 0.10 kWh/m3 * Q (pumping, mixers, sludge handling)
  MLSS          3,200 mg/L, a slow +-150 swing over 3 weeks, and a dip while rain pushes solids to the clarifiers
  Effluent TSS  3 + 0.9 (Q/Q_avg)^2 mg/L (clarifier load rises with flow): about 4 mg/L on a dry day and about
                7 mg/L at the peak of a rain event, under the example limit of 10
DO control: the controller holds DO at its setpoint (2.0 mg/L by day; band 1.5-2.5). Two situations are
planted for the analytics to find (both off with planted=False, which gives a clean plant with no rain):
  1. Night over-aeration: from 23:00 to 06:00 the night setpoint is 3.5 mg/L, an old setting nobody lowered.
     In the low-load hours of the night the blowers hold it, and air, and power, follow 1/(8.5 - DO).
  2. Rain: one rain event every 7 days, at 16:00, starting 3 days after the history start. A teaching device,
     not weather: real rain is not periodic. The spacing is shorter than the 14-day window, so every window
     the screen shows holds at least one whole event. Each event is a surge of rain inflow (peak 0.9 x the
     average flow) and a first flush of ammonia. The blowers hit their maximum, DO sags, nitrification capacity
     drops, and effluent NH4 climbs close to the (example) permit limit for a few hours.
     The size of each event's first flush is not drawn at random: it is set once per event, by bisection, so
     that the effluent peak of the model before measurement noise is 8.5 mg/L NH4-N (85% of the example limit
     of 10). The seed's noise therefore moves the flush mass (about 200-220 kg NH4-N), not the peak: every event
     lands near the limit and not over it, for any seed. With the measurement noise (2% + 0.03 mg/L) the hourly
     peak shown is about 8.1-9.1 mg/L (checked over seeds 1-20 and 45 days of clock, see tests/test_sites.py).
Noise is drawn from the hour index since the history start, not from the calendar date, so the plant looks
the same whatever day the server starts.

A control change (for the what-if of a recommendation) is (hours of day, setpoint): the DO setpoint in those
hours is replaced; the weather, the influent and the size of every rain event stay exactly the same.

Limits of the model, said wherever its numbers are shown: no temperature effect (in a real plant the biggest
driver of nitrification), no sludge age, no denitrification or phosphorus, one tank, steady-state DO at each
hour, a single lumped oxygen transfer factor. It shows directions and orders of magnitude, not a design.
"""

from __future__ import annotations

import math
import random
import statistics
from datetime import datetime, timedelta
from functools import lru_cache

SITE_NAME = "מט\"ש עמק-דמה (בדיוני)"
DESIGN_Q_M3D = 30000.0
Q_AVG = DESIGN_Q_M3D / 24.0          # m3/h
NH4_IN_AVG, COD_IN_AVG = 48.0, 700.0  # mg/L
RAIN_NH4, RAIN_COD = 3.0, 60.0        # mg/L in rain water
COD_REMOVAL = 0.92
_D = [0.62, 0.52, 0.46, 0.43, 0.45, 0.55, 0.78, 1.05, 1.25, 1.35, 1.38, 1.37,
      1.33, 1.28, 1.22, 1.16, 1.12, 1.12, 1.15, 1.18, 1.12, 1.00, 0.86, 0.73]
DIURNAL = [x * 24 / sum(_D) for x in _D]   # mean exactly 1
NIGHT_HOURS = (23, 0, 1, 2, 3, 4, 5)
DO_SP_DAY = 2.0
DO_BAND = (1.5, 2.5)
DO_SP_NIGHT_PLANTED = 3.5
CS = 8.5                     # mg/L, DO saturation in the tank (no depth correction)
O2_PER_NM3 = 0.279           # kg O2 in one Nm3 of air
SOTE, ALPHA = 0.28, 0.6
K_T = O2_PER_NM3 * SOTE * ALPHA   # kg O2 transferred per Nm3 at zero DO
AIR_MIN, AIR_MAX = 8000.0, 25000.0
E_BLOWER = 0.021             # kWh per Nm3
OTHER_FIXED_KW, OTHER_KWH_M3 = 150.0, 0.10
Y_O2_COD, O2_PER_N = 0.45, 4.57
ENDOG = 0.0015               # kg O2 per kg MLSS per h
V_AER = 12500.0              # m3
N_MAX, K_O, K_N = 135.0, 0.5, 0.5
U_MAX = 0.97
SMOOTH_TAU, SMOOTH_H = 6.0, 18
NE_TAU, NE_H = 3.0, 8
RAIN_FIRST_DAY, RAIN_EVERY_DAYS, RAIN_HOUR = 3, 7, 16
RAIN_Q_PEAK = 0.9 * Q_AVG    # extra inflow at the peak of a rain event
RAIN_ACTS_H = 96             # an event's inflow is cut after 4 days (its tail is below 0.05% of the peak by then)
RAIN_PEAK_TARGET = 8.5       # mg/L NH4-N: the effluent peak each event is sized for (85% of the example limit)
RAIN_FF_MAX = 600.0          # kg NH4-N: the bisection's upper bound for one first flush
TSS_BASE, TSS_K = 3.0, 0.9

MODEL_NOTE = ("מודל הדרכה מדומה, לא ASM1 ולא מכויל למתקן אמיתי. בלי השפעת טמפרטורה, גיל בוצה, דה-ניטריפיקציה וזרחן. "
              "מראה כיוונים וסדרי גודל, לא תכנון.")
RAIN_NOTE = ("הגשם במודל חוזר כל 7 ימים ב-16:00, כדי שבכל חלון של 14 ימים יהיה אירוע שלם. זה כלי הדרכה, לא מזג אוויר. "
             "גודל הזרימה הראשונה של כל אירוע נקבע כך שהשיא ביציאה, לפני רעש המדידה, יהיה 85% מהגבול לדוגמה.")


def _h(ts: datetime) -> datetime:
    return ts.replace(minute=0, second=0, microsecond=0, tzinfo=None)


def _day0(start: datetime) -> datetime:
    return _h(start).replace(hour=0)


def _key(ts: datetime, start: datetime) -> int:
    """Hours since the midnight before the history start. Noise is drawn from this index, not from the calendar,
    so the plant looks the same whatever day the server was started on."""
    return int((ts - _day0(start)).total_seconds() // 3600)


def rain_start(k: int, start: datetime) -> datetime:
    """Start of rain event k (k = 0 is the first one after the history start; negative k are before it)."""
    return _day0(start) + timedelta(days=RAIN_FIRST_DAY + RAIN_EVERY_DAYS * k, hours=RAIN_HOUR)


def rain_starts(t0: datetime, t1: datetime, start: datetime) -> list[datetime]:
    """Every rain event that starts in [t0, t1]."""
    k = math.floor((t0 - rain_start(0, start)) / timedelta(days=RAIN_EVERY_DAYS))
    out = []
    while rain_start(k, start) <= t1:
        if rain_start(k, start) >= t0:
            out.append(rain_start(k, start))
        k += 1
    return out


def _rain_shape(t: float) -> float:
    """Inflow shape of a rain event, 0..1: rises over 2 h, decays with a 12 h time constant, cut at 96 h."""
    if t < 0 or t >= RAIN_ACTS_H:
        return 0.0
    return t / 2.0 if t < 2 else math.exp(-(t - 2.0) / 12.0)


def _ff_shape(t: float) -> float:
    """First flush: a triangle over the first 6 hours, integrates to 1."""
    if t < 0 or t >= 6:
        return 0.0
    return (t + 0.5) / 9.0 if t < 3 else (6 - t - 0.5) / 9.0


def _acting(ts: datetime, start: datetime) -> list[int]:
    """Indexes of the rain events whose inflow can still act at ts."""
    period = timedelta(days=RAIN_EVERY_DAYS)
    k = math.floor((ts - rain_start(0, start)) / period)
    return [j for j in (k - 1, k) if 0 <= (ts - rain_start(j, start)).total_seconds() / 3600.0 < RAIN_ACTS_H]


def influent(ts: datetime, seed: int, start: datetime, planted: bool = True) -> dict:
    """Inflow and influent load at one hour."""
    return _influent(_h(ts), seed, start, planted, None)


@lru_cache(maxsize=200000)
def _influent(ts: datetime, seed: int, start: datetime, planted: bool, ff: tuple[int, float] | None) -> dict:
    """ff = (event index, first-flush kg NH4-N) overrides one event's flush; used only while sizing that event."""
    r = random.Random(f"{seed}:in:{_key(ts, start)}")
    d = DIURNAL[ts.hour]
    c = 0.7 + 0.3 * d
    q_dry = Q_AVG * d * (1 + r.gauss(0, 0.02))
    nh4_dry = NH4_IN_AVG * c * (1 + r.gauss(0, 0.03))
    cod_dry = COD_IN_AVG * c * (1 + r.gauss(0, 0.04))
    q_rain = n_ff = 0.0
    if planted:
        for k in _acting(ts, start):
            t = (ts - rain_start(k, start)).total_seconds() / 3600.0
            q_rain += RAIN_Q_PEAK * _rain_shape(t)
            if _ff_shape(t):
                mass = ff[1] if ff and ff[0] == k else flush(k, seed, start)
                n_ff += mass * _ff_shape(t)
    q = q_dry + q_rain
    n_load = (q_dry * nh4_dry + q_rain * RAIN_NH4) / 1000.0 + n_ff
    cod_load = (q_dry * cod_dry + q_rain * RAIN_COD) / 1000.0 + 10.0 * n_ff
    return {"q": q, "q_rain": q_rain, "n_load": n_load, "cod_load": cod_load,
            "nh4_in": 1000.0 * n_load / q, "cod_in": 1000.0 * cod_load / q}


def _smoothed(ts: datetime, seed: int, start: datetime, planted: bool, ff) -> tuple[float, float]:
    ws = [math.exp(-k / SMOOTH_TAU) for k in range(SMOOTH_H)]
    n = c = 0.0
    for k, w in enumerate(ws):
        x = _influent(ts - timedelta(hours=k), seed, start, planted, ff)
        n += w * x["n_load"]
        c += w * x["cod_load"]
    s = sum(ws)
    return n / s, c / s


def setpoint(ts: datetime, planted: bool = True, change: tuple | None = None) -> float:
    """The DO setpoint at ts: the plant's own setting, or the change's value in the change's hours."""
    if change and ts.hour in change[0]:
        return change[1]
    return DO_SP_NIGHT_PLANTED if planted and ts.hour in NIGHT_HOURS else DO_SP_DAY


def air_for(od: float, do: float) -> float:
    """Air (Nm3/h) that transfers od kg O2/h while the tank holds do mg/L."""
    return od / (K_T * (CS - do) / CS)


def _balance(n_eff: float, cod_eff: float, q: float, nh4_in: float, endog: float, do: float) -> tuple[float, float, float]:
    """At a given DO: effluent NH4 of the hourly balance (mg/L), NH4-N removed (kg/h), O2 demand (kg/h)."""
    cap = N_MAX * do / (K_O + do)
    u = min(n_eff / cap, U_MAX)
    ne = min(K_N * u / (1 - u), nh4_in)
    n_removed = max(0.0, n_eff - q * ne / 1000.0)
    od = Y_O2_COD * COD_REMOVAL * cod_eff + O2_PER_N * n_removed + endog
    return ne, n_removed, od


@lru_cache(maxsize=200000)
def _state(ts: datetime, seed: int, start: datetime, planted: bool, change: tuple | None, ff=None) -> dict:
    """The hourly balance, before the tank's mixing is applied to the effluent."""
    inf = _influent(ts, seed, start, planted, ff)
    n_eff, cod_eff = _smoothed(ts, seed, start, planted, ff)
    sp = setpoint(ts, planted, change)
    day = (ts - _h(start)).total_seconds() / 86400.0
    storm_frac = min(1.0, max(0.0, inf["q_rain"] / RAIN_Q_PEAK))
    mlss = 3200 + 150 * math.sin(2 * math.pi * day / 21.0) - 350 * storm_frac
    endog = ENDOG * mlss * V_AER / 1000.0
    bal = lambda d: _balance(n_eff, cod_eff, inf["q"], inf["nh4_in"], endog, d)  # noqa: E731
    ne, n_removed, od = bal(sp)
    need = air_for(od, sp)
    do, air = sp, need
    if need < AIR_MIN or need > AIR_MAX:
        # the blowers are at a limit: DO is whatever balances demand and supply at that airflow. Demand minus
        # supply rises with DO (more nitrification, less driving force), so bisection finds the one root.
        air = AIR_MIN if need < AIR_MIN else AIR_MAX
        lo, hi = (sp, 7.0) if need < AIR_MIN else (0.2, sp)
        for _ in range(40):
            mid = (lo + hi) / 2
            if bal(mid)[2] - air * K_T * (CS - mid) / CS > 0:
                hi = mid
            else:
                lo = mid
        do = (lo + hi) / 2
        ne, n_removed, od = bal(do)
    return {"inf": inf, "n_eff": n_eff, "sp": sp, "mlss": mlss, "do": do, "air": air, "od": od, "ne": ne}


def _ne_mixed(ts: datetime, seed: int, start: datetime, planted: bool, change, ff=None) -> float:
    """Effluent NH4 after the tank's mixing: the hourly balance weighted over the last 8 h (3 h constant)."""
    ws = [math.exp(-k / NE_TAU) for k in range(NE_H)]
    return sum(w * _state(ts - timedelta(hours=k), seed, start, planted, change, ff)["ne"] for k, w in enumerate(ws)) / sum(ws)


@lru_cache(maxsize=4096)
def flush(k: int, seed: int, start: datetime) -> float:
    """First-flush mass (kg NH4-N) of rain event k, sized by bisection so that the effluent peak in the 14 hours
    after the rain starts, before measurement noise, is RAIN_PEAK_TARGET under the plant's own control.
    Monotone: more ammonia, more oxygen demand, lower DO once the blowers are at their maximum, higher NH4."""
    t0 = rain_start(k, start)

    def peak(mass: float) -> float:
        return max(_ne_mixed(t0 + timedelta(hours=j), seed, start, True, None, (k, mass)) for j in range(15))

    lo, hi = 0.0, RAIN_FF_MAX
    if peak(lo) >= RAIN_PEAK_TARGET:
        return lo
    if peak(hi) <= RAIN_PEAK_TARGET:
        return hi
    for _ in range(22):
        mid = (lo + hi) / 2
        if peak(mid) > RAIN_PEAK_TARGET:
            hi = mid
        else:
            lo = mid
    return round((lo + hi) / 2, 2)


def hour(ts: datetime, seed: int, start: datetime, planted: bool = True, change: tuple | None = None) -> dict:
    """Every tag of the plant at one hour. change = (hours of day, setpoint) for a what-if."""
    ts = _h(ts)
    st = _state(ts, seed, start, planted, change)
    inf = st["inf"]
    ne = _ne_mixed(ts, seed, start, planted, change)
    r = random.Random(f"{seed}:out:{_key(ts, start)}")
    blower = E_BLOWER * st["air"]
    q = inf["q"]
    other = OTHER_FIXED_KW + OTHER_KWH_M3 * q
    return {
        "ts": ts.isoformat(timespec="minutes"), "hour": ts.hour, "night": ts.hour in NIGHT_HOURS,
        "inflow_m3h": round(q, 1), "rain_m3h": round(inf["q_rain"], 1),
        "nh4_in_mgl": round(inf["nh4_in"], 2), "cod_in_mgl": round(inf["cod_in"], 1),
        "n_load_kgh": round(inf["n_load"], 2), "n_load_seen_kgh": round(st["n_eff"], 2),
        "do_setpoint_mgl": st["sp"], "do_mgl": round(max(0.1, st["do"] + r.gauss(0, 0.05)), 2),
        "air_nm3h": round(st["air"]), "o2_demand_kgh": round(st["od"], 1),
        "blower_kw": round(blower, 1), "other_kw": round(other, 1), "total_kw": round(blower + other, 1),
        "mlss_mgl": round(st["mlss"] + r.gauss(0, 25)),
        "nh4_out_mgl": round(max(0.05, ne * (1 + r.gauss(0, 0.02)) + r.gauss(0, 0.03)), 2),
        "nh4_removed_kgh": round(max(0.0, q * (inf["nh4_in"] - ne) / 1000.0), 2),
        "tss_out_mgl": round(max(1.0, TSS_BASE + TSS_K * (q / Q_AVG) ** 2 + r.gauss(0, 0.3)), 1),
    }


def series(end: datetime, hours: int, seed: int, start: datetime, planted: bool = True,
           change: tuple | None = None) -> list[dict]:
    """`hours` hourly records ending at `end` (inclusive)."""
    end = _h(end)
    return [hour(end - timedelta(hours=k), seed, start, planted, change) for k in range(hours - 1, -1, -1)]


# ---------------------------------------------------------------- analytics (from the tags, as on a real plant)
OVERAIR_DO_MARGIN = 0.5      # mg/L above the top of the band
OVERAIR_LOAD_RATIO = 0.75    # load below 75% of the window's average
OVERAIR_MIN_HOURS = 3        # at least 3 hours of the day must qualify
NEAR_LIMIT_PCT = 80.0
HOLD_NH4_PCT = 30.0          # do not lower the setpoint when effluent NH4 is above this share of the limit
RAIN_FLAG = 1.3              # inflow above 1.3 x the average: a rain hour


def dm(ts: str) -> str:
    """2026-11-19T21:00 -> 19.11 21:00 (the form the screen uses); a bare date -> 19.11."""
    s = f"{ts[8:10]}.{ts[5:7]}"
    return s + (" " + ts[11:16] if len(ts) > 10 else "")


def hours_label(hs: list[int]) -> str:
    """[1, 2, 3, 4, 5] -> 01:00-06:00 (consecutive hours of the day, possibly across midnight)."""
    if not hs:
        return ""
    s = set(hs)
    first = next((h for h in hs if (h - 1) % 24 not in s), hs[0])
    n = len(hs)
    return f"{first:02d}:00-{(first + n) % 24:02d}:00"


def _tariff() -> dict:
    """The official TOU tariff (tariff.py), high voltage, average of the off-peak hours. Every night hour
    from 23:00 to 06:00 is off-peak in all three seasons (peak ends at 22:00 or 23:00)."""
    from . import tariff

    a = tariff.averages("hv")
    if not a:
        return {"available": False, "ils_kwh": None,
                "note": "קובץ התעריף הרשמי לא נמצא, ולכן אין סכום בשקלים. האנרגיה בקוט\"ש מוצגת."}
    return {"available": True, "ils_kwh": a["off_peak_only_ils_kwh"], "level_he": a["level_he"],
            "note": f"תעריף תעו\"ז רשמי של רשות החשמל, {a['level_he']}, ממוצע שעות השפל (כל שעות הלילה הן שפל). "
                    "רכיב האנרגיה בלבד, בלי רכיב קיבולת ובלי מע\"מ. הנחה: המתקן מחובר במתח גבוה."}


def overaeration(rows: list[dict]) -> dict:
    """Hours of the day when the plant is typically over-aerated: over the window, the median DO at that hour is
    above the band (by 0.5 mg/L) while the median load at that hour is below 75% of the window's average. A median
    over every day of the window, so one rainy night does not change which hours qualify, and the window can slide
    an hour at a time without the answer jumping. Also returns, for every hour of the day where the DO setpoint
    tag is above the band, why it is or is not counted (load and blower use at that hour)."""
    if not rows:
        return {"hours_of_day": [], "hours": [], "profile": []}
    mean_load = statistics.fmean(r["n_load_seen_kgh"] for r in rows)
    by: dict[int, list[dict]] = {}
    for r in rows:
        by.setdefault(r["hour"], []).append(r)
    prof = []
    for h in sorted(by):
        rs = by[h]
        p = {"hour": h, "days": len(rs), "setpoint_mgl": statistics.median(r["do_setpoint_mgl"] for r in rs),
             "do_median_mgl": round(statistics.median(r["do_mgl"] for r in rs), 2),
             "load_pct_of_avg": round(100 * statistics.median(r["n_load_seen_kgh"] for r in rs) / mean_load),
             "air_pct_of_max": round(100 * statistics.median(r["air_nm3h"] for r in rs) / AIR_MAX)}
        p["counted"] = (len(rs) >= 3 and p["do_median_mgl"] > DO_BAND[1] + OVERAIR_DO_MARGIN
                        and p["load_pct_of_avg"] < 100 * OVERAIR_LOAD_RATIO)
        prof.append(p)
    hod = [p["hour"] for p in prof if p["counted"]]
    if len(hod) < OVERAIR_MIN_HOURS:
        hod = []
    # order the hours as they follow each other in a night (23, 0, 1, ... not 0, 1, ..., 23)
    hod.sort(key=lambda h: (h - 12) % 24)
    high_sp = [p for p in prof if p["setpoint_mgl"] > DO_BAND[1]]
    hours = [r for r in rows if r["hour"] in hod and r["do_mgl"] > DO_BAND[1] + OVERAIR_DO_MARGIN]
    return {"hours_of_day": hod, "label": hours_label(hod), "mean_load_kgh": round(mean_load, 2),
            "hours": [{"ts": r["ts"], "do_mgl": r["do_mgl"], "air_nm3h": r["air_nm3h"]} for r in hours],
            "high_setpoint_hours": [p["hour"] for p in sorted(high_sp, key=lambda p: (p["hour"] - 12) % 24)],
            "not_counted": [p for p in sorted(high_sp, key=lambda p: (p["hour"] - 12) % 24) if p["hour"] not in hod],
            "profile": prof}


def _night_of(ts: str) -> str:
    """The night an hour belongs to, named by the evening's date (hours before noon belong to the night before)."""
    t = datetime.fromisoformat(ts)
    return (t - timedelta(hours=12)).date().isoformat()


def whatif(rows: list[dict], change: tuple, seed: int, start: datetime, planted: bool = True) -> dict:
    """The same window run again by the model with one control change, nothing else different (same weather,
    same influent, same rain events). Energy saved, and the effluent before and after, in the hours the change
    touches: the changed hours themselves and the 7 hours after each (the tank mixes, so the effluent lags)."""
    alt = series(datetime.fromisoformat(rows[-1]["ts"]), len(rows), seed, start, planted, change)
    hod = set(change[0])
    lag = {(h + j) % 24 for h in hod for j in range(NE_H)}
    changed = [i for i, r in enumerate(rows) if r["hour"] in hod]
    touched = [i for i, r in enumerate(rows) if r["hour"] in lag]
    saved = sum(rows[i]["blower_kw"] - alt[i]["blower_kw"] for i in range(len(rows)))
    nights = len(changed) / len(hod)      # night-equivalents: a night cut by the window's edge counts by its share
    return {"rows": alt, "changed_hours": len(changed), "nights": round(nights, 2),
            "nights_whole": len({_night_of(rows[i]["ts"]) for i in changed}),
            "saved_kwh": saved, "saved_kwh_per_night": saved / nights if nights else 0.0,   # rounded only for display
            "nh4_max_now": max(rows[i]["nh4_out_mgl"] for i in touched),
            "nh4_max_after": max(alt[i]["nh4_out_mgl"] for i in touched),
            "nh4_max_after_at": alt[max(touched, key=lambda i: alt[i]["nh4_out_mgl"])]["ts"],
            "do_min_after": min(alt[i]["do_mgl"] for i in changed)}


def analyse(rows: list[dict], permit: dict, seed: int, start: datetime, planted: bool = True) -> dict:
    """KPIs, findings and the recommendation for site B over the rows given (hourly)."""
    if not rows:
        return {"kpis": {}, "findings": [], "permit": [], "recommendation": None}
    days = len(rows) / 24.0
    m3 = sum(r["inflow_m3h"] for r in rows)
    kwh = sum(r["total_kw"] for r in rows)
    kwh_air = sum(r["blower_kw"] for r in rows)
    n_kg = sum(r["nh4_removed_kgh"] for r in rows)
    kpis = {"days": round(days, 1), "treated_m3_per_day": round(m3 / days), "energy_kwh_per_day": round(kwh / days),
            "kwh_per_m3": round(kwh / m3, 3), "aeration_kwh_per_m3": round(kwh_air / m3, 3),
            "aeration_share_pct": round(100 * kwh_air / kwh, 1),
            "nh4_removed_kg_per_day": round(n_kg / days), "aeration_kwh_per_kg_nh4": round(kwh_air / n_kg, 2) if n_kg else None}
    tf = _tariff()
    # effluent against the (example) permit
    lim_n, lim_t = permit["nh4_n_mgl_max"], permit["tss_mgl_max"]
    perm = []
    for key, label, lim in (("nh4_out_mgl", "NH4-N ביציאה", lim_n), ("tss_out_mgl", "TSS ביציאה", lim_t)):
        vals = [r[key] for r in rows]
        mx = max(vals)
        at = rows[vals.index(mx)]["ts"]
        perm.append({"key": key, "label": label, "unit": "mg/L", "limit": lim, "max": mx, "max_at": at,
                     "stat_he": "שיא שעתי בחלון",
                     "avg": round(sum(vals) / len(vals), 2), "pct_of_limit": round(100 * mx / lim, 1),
                     "margin": round(lim - mx, 2), "hours_over": sum(1 for v in vals if v > lim),
                     "status": "breach" if mx > lim else "near" if 100 * mx / lim >= NEAR_LIMIT_PCT else "ok"})
    findings = []
    # 1. over-aeration in the low-load hours of the night
    oa = overaeration(rows)
    reco = None
    if oa["hours_of_day"]:
        hod = oa["hours_of_day"]
        sp_now = statistics.median(r["do_setpoint_mgl"] for r in rows if r["hour"] in hod)
        change = (tuple(sorted(hod)), DO_SP_DAY)
        wi = whatif(rows, change, seed, start, planted)
        per_night = wi["saved_kwh_per_night"]
        year_kwh = per_night * 365
        cost = {"saved_kwh_window": round(wi["saved_kwh"]), "nights": wi["nights_whole"], "night_equivalents": wi["nights"],
                "hours_label": oa["label"], "kwh_per_night": round(per_night), "kwh_per_year": round(year_kwh, -2),
                "tariff_ils_per_kwh": tf["ils_kwh"],
                "ils_window": round(wi["saved_kwh"] * tf["ils_kwh"]) if tf["available"] else None,
                "ils_per_year": round(year_kwh * tf["ils_kwh"], -2) if tf["available"] else None,
                "tariff_note": tf["note"],
                "note": (f"הערכה ממודל ההדרכה: אותו חלון רץ שוב עם נקודת עבודה של {DO_SP_DAY:.1f} mg/L בשעות {oa['label']} בלבד, "
                         "באותו מזג אוויר ובאותה כניסה. החיסכון הוא ההפרש בהספק המפוחים. שנתי: ממוצע ללילה כפול 365.")}
        prof = {p["hour"]: p for p in oa["profile"]}
        do_med = statistics.median(prof[h]["do_median_mgl"] for h in hod)
        load_max = max(prof[h]["load_pct_of_avg"] for h in hod)
        why_not = ""
        if oa["not_counted"]:
            nc = oa["not_counted"]
            hrs = hours_label([p["hour"] for p in nc])
            lo_l, hi_l = min(p["load_pct_of_avg"] for p in nc), max(p["load_pct_of_avg"] for p in nc)
            lo_a, hi_a = min(p["air_pct_of_max"] for p in nc), max(p["air_pct_of_max"] for p in nc)
            rng = lambda a, b: f"{a}%" if a == b else f"{a}%-{b}%"  # noqa: E731
            why_not = (f"גם בשעות {hrs} נקודת העבודה {max(p['setpoint_mgl'] for p in nc):.1f} mg/L, "
                       f"אבל הכלל לא סופר אותן: העומס שם עדיין {rng(lo_l, hi_l)} מהממוצע (עומס הערב עדיין באגן), "
                       f"והכלל סופר רק שעות שבהן העומס מתחת ל-{OVERAIR_LOAD_RATIO:.0%}. המפוחים שם ב-{rng(lo_a, hi_a)} "
                       "מהמקסימום. אם גם שם הערך מיותר, זו בדיקה נפרדת של מהנדס התהליך. ההמלצה לא נוגעת בשעות האלה, "
                       "והחיסכון והסיכון לא כוללים אותן")
        findings.append({
            "site": "B", "kind": "night_overaeration", "severity": "medium",
            "title": f"אוורור יתר בשעות {oa['label']}",
            "evidence": (f"בשעות {oa['label']} ה-DO בחציון {do_med:.1f} mg/L, מעל הטווח {DO_BAND[0]}-{DO_BAND[1]} mg/L, "
                         f"כשהעומס עד {load_max}% מהממוצע. נקודת העבודה שם {sp_now:.1f} mg/L. "
                         f"{len(oa['hours'])} שעות כאלה ב-{wi['nights_whole']} לילות בחלון"),
            "why_not": why_not,
            "since": oa["hours"][0]["ts"] if oa["hours"] else rows[0]["ts"],
            "impact": f"כ-{per_night:,.0f} kWh של מפוחים בלילה מעבר לנדרש",
            "cost_estimate": cost,
            "suggested_action": f"להוריד את נקודת העבודה של DO בשעות {oa['label']} ל-{DO_SP_DAY:.1f} mg/L, אחרי בדיקה של מהנדס התהליך.",
        })
        reco = {
            "title": f"להוריד את נקודת העבודה של DO בשעות {oa['label']} מ-{sp_now:.1f} ל-{DO_SP_DAY:.1f} mg/L",
            "change": {"tag": f"DO setpoint, אגן אוורור, שעות {oa['label']}", "hours_of_day": list(hod), "hours_label": oa["label"],
                       "from_mgl": sp_now, "to_mgl": DO_SP_DAY, "delta_mgl": round(DO_SP_DAY - sp_now, 1)},
            "saving": cost,
            "why_not": why_not,
            "effluent_risk": {"night_nh4_max_now": wi["nh4_max_now"], "night_nh4_max_after": wi["nh4_max_after"],
                              "max_after_at": wi["nh4_max_after_at"], "limit": lim_n,
                              "after_pct_of_limit": round(100 * wi["nh4_max_after"] / lim_n, 1),
                              "night_do_min_after": wi["do_min_after"],
                              "note": (f"לפי מודל ההדרכה, אותו חלון עם השינוי: ה-NH4 ביציאה בשעות {oa['label']} ובשבע השעות שאחריהן "
                                       "(האגן מתערבב, ולכן היציאה מגיבה באיחור), לפני ואחרי. כולל הלילות שאחרי גשם. "
                                       "במתקן אמיתי בודקים בניסיון של כמה לילות.")},
            "do_not_if": [f"ה-NH4 ביציאה מעל {lim_n * HOLD_NH4_PCT / 100:.0f} mg/L ({HOLD_NH4_PCT:.0f}% מההיתר) בתחילת הלילה",
                          f"יש התרעת גשם או שהספיקה מעל {RAIN_FLAG} מהממוצע: אחרי גשם העומס בלילה לא נמוך",
                          f"ה-DO יורד מתחת ל-{DO_BAND[0]} mg/L אחרי השינוי: מחזירים את נקודת העבודה"],
            "ref": "sites-B-night-do",
        }
    # 2. effluent ammonia close to the permit, after a rain event
    pn = perm[0]
    if pn["status"] != "ok":
        k = next(i for i, r in enumerate(rows) if r["ts"] == pn["max_at"])
        before = rows[max(0, k - 24):k + 1]
        qpk = max(before, key=lambda r: r["inflow_m3h"])
        dmin = min(before, key=lambda r: r["do_mgl"])
        rain = qpk["rain_m3h"] > 0.1 * Q_AVG
        findings.append({
            "site": "B", "kind": "effluent_nh4_near_limit", "severity": "high" if pn["status"] == "breach" else "medium",
            "title": "שיא אמוניה ביציאה, קרוב לגבול ההיתר" + (" אחרי גשם" if rain else ""),
            "after_rain": rain,
            "evidence": f"NH4-N ביציאה הגיע ל-{pn['max']:.1f} mg/L ב-{dm(pn['max_at'])}, {pn['pct_of_limit']:.0f}% מהגבול "
                        f"של {lim_n:.0f} mg/L (היתר לדוגמה). מרווח {pn['margin']:.1f} mg/L. "
                        + (f"לפני כן: ספיקה של {qpk['inflow_m3h']:,.0f} m³/h ב-{dm(qpk['ts'])} (פי {qpk['inflow_m3h'] / Q_AVG:.1f} מהממוצע), "
                           f"ו-DO ירד ל-{dmin['do_mgl']:.1f} mg/L כשהמפוחים הגיעו למקסימום" if rain else ""),
            "since": pn["max_at"],
            "impact": "בגשם הבא הגבול עלול להיחצות. שעות מעל הגבול בחלון: " + str(pn["hours_over"]),
            "suggested_action": "לפני גשם צפוי: לוודא שכל המפוחים זמינים, לא להוריד DO, ולבדוק אגירה של הזרימה הראשונה. "
                                "לבדוק דגימת מעבדה של אותן שעות מול המכשיר המקוון.",
        })
    return {"kpis": kpis, "findings": findings, "permit": perm, "overaeration": oa, "recommendation": reco,
            "tariff": tf}
