"""Finance: operating cost, budget against actual, variance analysis and a forecast to year end.

Deterministic code only; no language model anywhere. Where each number comes from:

- Energy actual is computed from the simulated plant, never typed in. For each running hour of each train:
  production (kpi_trend production_m3, hourly) x specific energy (kpi_trend sec_kwh_m3, hourly) = kWh, priced at the
  official time-of-use rate of that very hour (tariff.rate_at: season by month, Israeli day type, the peak hours of
  table 5.1-1, high voltage). Energy component only: no capacity component, no VAT, holidays counted as ordinary
  days. Hours in CIP have no energy in the figure.
- Energy budget: a synthetic plan (data/finance_budget.json): m3 a day spread evenly over the hours, kWh per m3, and
  each hour at the table rate of that hour adjusted by the budget's stated assumption (-1%, an example, not a real
  tariff change). The variance is split hour by hour and summed (V, K = actual m3 and kWh of the hour, v = plan m3 of
  the hour, r = table rate of the hour, b = budget rate of the hour):
      volume     = sum (V - v) x SEC_plan x b
      efficiency = sum (K - SEC_plan x V) x b
      price      = sum K x (r - b)
  The three add up to actual - budget exactly (algebra, tested).
- Membranes: the number of CIP cleanings comes from the plant's event log (plant_events); the price of a clean and the
  replacement provision are examples.
- Chemicals, maintenance, labour, other: synthetic ledger (data/finance_actuals.json), labelled as such.
- The window is what the historian serves (90 days at most) within the calendar year of the plant clock. Partial
  months: the non-energy budget and the synthetic ledger are taken in proportion to the hours covered.
- Forecast to year end, only with at least three full weeks of data: kWh a day and the other lines a day from the last
  28 full days; every remaining hour priced at its own rate in the table. Range: the lowest and the highest week.
"""

from __future__ import annotations

import csv
import io
import json
import re
import statistics
import threading
from calendar import monthrange
from datetime import date, datetime, timedelta

from . import analytics, config, tariff, tools
from .historian import current_path, latest_ts, open_ro

CALLER = "plugin:finance"
BUDGET_PATH = config.ROOT / "data" / "finance_budget.json"
ACTUALS_PATH = config.ROOT / "data" / "finance_actuals.json"
WINDOW_DAYS = 90           # the most kpi_trend serves, and about what the historian holds
RUN_RATE_DAYS = 28         # the run-rate: the last four full weeks
MIN_REPORT_DAYS = 7        # a month with less than a week of data is not the one the report is about
MIN_FORECAST_WEEKS = 3     # fewer full weeks than this: no forecast and no range
MONTH_HE = ["ינואר", "פברואר", "מרץ", "אפריל", "מאי", "יוני", "יולי", "אוגוסט", "ספטמבר", "אוקטובר", "נובמבר", "דצמבר"]
SOURCE_HE = {"computed": "מחושב מהמתקן", "mixed": "חלקית מחושב", "synthetic": "סינתטי"}
EFFECT_HE = {"volume": "כמות", "efficiency": "נצילות", "price": "מחיר"}
TARIFF_HOW = ("כל שעת ריצה בתעריף של אותה שעה: עונה לפי החודש, סוג היום (א' עד ה', שישי, שבת) ושעות הפסגה שבלוח. "
              "רכיב האנרגיה בלבד, בלי רכיב הקיבולת ובלי מע\"מ. חגים וערבי חג נספרו כימים רגילים.")

_lock = threading.Lock()
_cache: dict = {}


# ---------------------------------------------------------------- small helpers
def _load(path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _ils(v: float) -> str:
    return f"₪{abs(v):,.0f}"


def _sg(v: float) -> str:
    return ("+" if v > 0 else "-" if v < 0 else "") + _ils(v)


def _vs(v: float) -> str:
    return f"מעל התקציב ב-{_ils(v)}" if v > 0 else f"מתחת לתקציב ב-{_ils(v)}" if v < 0 else "בדיוק לפי התקציב"


def _pct(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


def _month_hours(y: int, m: int) -> int:
    return monthrange(y, m)[1] * 24


def _dm(d: date | datetime) -> str:
    return f"{d.day:02d}.{d.month:02d}"


def _mk(d: date | datetime) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _hk(d: datetime) -> str:
    """The key kpi_trend gives an hourly point: 2026-11-25T16."""
    return d.strftime("%Y-%m-%dT%H")


def _hours(first: datetime, last: datetime) -> list[datetime]:
    """Every hour from `first` to `last`, both included."""
    out, h = [], first.replace(minute=0, second=0, microsecond=0)
    while h <= last:
        out.append(h)
        h += timedelta(hours=1)
    return out


def window_start(end: datetime, first: datetime, days: int = WINDOW_DAYS) -> datetime:
    """The analysed window starts at the latest of: `days` before the plant clock, the first reading, 1 January."""
    return max(end - timedelta(days=days), first, datetime(end.year, 1, 1))


# ---------------------------------------------------------------- the plant's own numbers
def plant_inputs(days: int = WINDOW_DAYS) -> dict:
    """Everything the screen takes from the plant. The series come through the shared tools (audited, read-only);
    the pump's daily ratio to its model and the totals for the reconciliation are read-only historian queries."""
    con = open_ro()
    try:
        end = latest_ts(con)
        first = con.execute("SELECT MIN(ts) FROM readings").fetchone()[0]
    finally:
        con.close()
    trains = {}
    for t in config.TRAINS:
        trains[t] = {m: tools.call("kpi_trend", {"metric": m, "train": t, "days": days, "bucket": "hour"}, caller=CALLER)["points"]
                     for m in ("production_m3", "sec_kwh_m3")}
    an = tools.call("anomalies", {"days": 30}, caller=CALLER)
    cips = tools.call("plant_events", {"kind": "CIP", "days": days}, caller=CALLER)
    start = window_start(datetime.fromisoformat(end), datetime.fromisoformat(first), days).isoformat(timespec="minutes")
    pump = next((f for f in (an or {}).get("findings", []) if f.get("kind") == "pump_efficiency"), None)
    con = open_ro()
    try:
        ratio = {pump["train"]: analytics._rolling_ratio(con, pump["train"], start)} if pump else {}
        r = con.execute("SELECT SUM(power_kw), SUM(CASE WHEN status='RUN' THEN power_kw ELSE 0 END), "
                        "SUM(CASE WHEN status='RUN' THEN perm_flow ELSE 0 END) FROM readings WHERE ts>=? AND ts<=?",
                        (start, end)).fetchone()
    finally:
        con.close()
    return {"end": end, "first": first, "days": days, "trains": trains, "anomalies": an, "cips": cips, "pump_ratio": ratio,
            "historian": {"from": start, "kwh_all": r[0] or 0.0, "kwh_run": r[1] or 0.0, "m3_run": r[2] or 0.0}}


def hourly_energy(trains: dict) -> dict[str, dict]:
    """hour -> {m3, kwh, by_train}. kWh of a train-hour = its production x its specific energy in that hour."""
    out: dict[str, dict] = {}
    for t, s in trains.items():
        sec = {p["t"]: p["v"] for p in s["sec_kwh_m3"]}
        for p in s["production_m3"]:
            m3, k = p["v"] or 0.0, sec.get(p["t"])
            h = out.setdefault(p["t"], {"m3": 0.0, "kwh": 0.0, "by_train": {}})
            h["m3"] += m3
            if k is not None:
                h["kwh"] += m3 * k
                h["by_train"][t] = h["by_train"].get(t, 0.0) + m3 * k
    return out


def decompose(rows, v_plan_h: float, s_plan: float) -> dict:
    """Energy cost variance in three effects that add up to actual - budget exactly.
    rows: (m3, kWh, table rate, budget rate) for every covered hour; an hour with no production has m3 = kWh = 0."""
    a = bud = vol = eff = price = 0.0
    for v, k, r, b in rows:
        a += k * r
        bud += v_plan_h * s_plan * b
        vol += (v - v_plan_h) * s_plan * b
        eff += (k - s_plan * v) * b
        price += k * (r - b)
    return {"actual": a, "budget": bud, "variance": a - bud, "volume": vol, "efficiency": eff, "price": price}


def _round_effects(x: dict) -> dict:
    """Whole shekels that still add up: the rounding difference (at most a shekel or two) goes to price."""
    a, b = round(x["actual"]), round(x["budget"])
    vol, eff = round(x["volume"]), round(x["efficiency"])
    return {"actual": a, "budget": b, "variance": a - b, "volume": vol, "efficiency": eff, "price": a - b - vol - eff}


# ---------------------------------------------------------------- the analysis
def compute(inp: dict, budget: dict | None = None, ledger: dict | None = None) -> dict:
    budget = budget or _load(BUDGET_PATH)
    ledger = ledger or _load(ACTUALS_PATH)
    eb = budget["energy"]
    end = datetime.fromisoformat(inp["end"])
    year = end.year
    start = window_start(end, datetime.fromisoformat(inp["first"]), inp["days"])
    sched = tariff.schedule(eb.get("tariff_level", "hv"))
    if not sched:
        return {"available": False, "as_of": inp["end"],
                "missing": "קובץ התעריף הרשמי (data/real/il_tou_tariff.json) לא נמצא או לא תקין, ולכן אי אפשר לתמחר את האנרגיה "
                           "של המתקן. המסך לא מציג סכום אנרגיה שלא חושב, ואין דוח לשליחה."}
    adj_pct = eb.get("budget_rate_vs_table_pct", 0)
    adj = 1 + adj_pct / 100
    s_b, v_day = eb["plan_sec_kwh_m3"], eb["plan_m3_per_day"]
    v_h = v_day / 24
    rates: dict[str, dict] = {}

    def rate(h: datetime) -> dict:
        k = _hk(h)
        if k not in rates:
            rates[k] = tariff.rate_at(h, sched=sched)
        return rates[k]

    covered = _hours(start, end)
    hourly = {k: v for k, v in hourly_energy(inp["trains"]).items() if _hk(start) <= k <= _hk(end)}
    zero = {"m3": 0.0, "kwh": 0.0, "by_train": {}}
    rows = {}  # hour key -> (m3, kWh, table rate, budget rate)
    for h in covered:
        x, r = hourly.get(_hk(h), zero), rate(h)["ils_kwh"]
        rows[_hk(h)] = (x["m3"], x["kwh"], r, r * adj)
    cover: dict[str, int] = {}
    for h in covered:
        cover[_mk(h)] = cover.get(_mk(h), 0) + 1
    months = sorted(cover)

    lines_b = {ln["key"]: ln for ln in budget["lines"]}
    mem_b, mem_a = lines_b["membranes"], ledger["membranes"]
    cips = [c for c in inp["cips"] if start.isoformat(timespec="minutes") <= c["ts"] <= inp["end"]]
    findings = (inp.get("anomalies") or {}).get("findings", [])
    pump = next((f for f in findings if f.get("kind") == "pump_efficiency"), None)
    intake = [f for f in findings if f.get("kind") == "intake_event"]
    ratio = dict((inp.get("pump_ratio") or {}).get(pump["train"], [])) if pump else {}

    def _frac(mk: str) -> float:
        return cover[mk] / _month_hours(int(mk[:4]), int(mk[5:]))

    def other_line(key: str, mk: str, frac: float) -> dict:
        m = int(mk[5:]) - 1
        b = lines_b[key]
        return {"key": key, "name": b["name"], "what": b["what"], "budget": b["monthly"][m] * frac,
                "actual": ledger["lines"][key][m] * frac, "source": "synthetic",
                "basis": "ספר חשבונות לדוגמה (data/finance_actuals.json)"}

    def membranes_line(n_cip: int, frac: float) -> dict:
        return {"key": "membranes", "name": mem_b["name"], "what": mem_b["what"],
                "budget": (mem_b["plan_cip_per_month"] * mem_b["cost_per_cip_ils"] + mem_b["replacement_provision_monthly"]) * frac,
                "actual": n_cip * mem_a["cost_per_cip_ils"] + mem_a["replacement_provision_monthly"] * frac,
                "cip": n_cip, "cip_plan": mem_b["plan_cip_per_month"] * frac, "source": "mixed", "basis": ""}

    def pump_in(hks: list[str]) -> dict | None:
        """The pump's extra energy, hour by hour: kWh of its train x (ratio - 1) / ratio, the ratio of that day to the
        pump model (analytics, the same one the anomaly uses), from the finding's start date, inside the period."""
        if not pump or not ratio:
            return None
        kwh = ils = ils_b = 0.0
        days_in = set()
        for k in hks:
            d = k[:10]
            if d < pump["since"] or d not in ratio:
                continue
            kt = hourly.get(k, zero)["by_train"].get(pump["train"], 0.0)
            if not kt:
                continue
            ex = kt * (ratio[d] - 1) / ratio[d]
            _, _, r, b = rows[k]
            kwh, ils, ils_b = kwh + ex, ils + ex * r, ils_b + ex * b
            days_in.add(d)
        if kwh <= 0:
            return None
        last = list(ratio.values())[-3:]
        return {"train": pump["train"], "since": pump["since"], "evidence": pump.get("evidence", ""),
                "pct_now": round(100 * (statistics.mean(last) - 1), 1), "days": len(days_in),
                "first_day": min(days_in), "last_day": max(days_in),
                "kwh": round(kwh), "ils": round(ils), "ils_budget_rate": round(ils_b),
                "example_tariff": config.ENERGY_TARIFF_ILS_KWH}

    def period(key: str, label: str, mks: list[str], p_start: datetime, p_end: datetime, partial: bool) -> dict:
        hks = [k for k in rows if k[:7] in mks]
        hours = len(hks)
        ex = decompose((rows[k] for k in hks), v_h, s_b)
        er = _round_effects(ex)
        v_a = sum(rows[k][0] for k in hks)
        k_a = sum(rows[k][1] for k in hks)
        k_peak = sum(rows[k][1] for k in hks if rates[k]["block"] == "peak")
        s_a = k_a / v_a if v_a else 0.0
        v_b = v_h * hours
        k_b = v_b * s_b
        r_a = ex["actual"] / k_a if k_a else 0.0
        r_b = ex["budget"] / k_b if k_b else 0.0
        seasons = sorted({rates[k]["season_he"] for k in hks})
        energy = {"key": "energy", "name": "אנרגיה", "what": "חשמל לקטע ה-RO (משאבות לחץ גבוה, ERD, בוסטר)",
                  "budget": ex["budget"], "actual": ex["actual"], "source": "computed",
                  "basis": f"ייצור × אנרגיה סגולית לכל שעת ריצה מההיסטוריון (kpi_trend לפי שעה) × תעו\"ז רשמי של אותה שעה, "
                           f"{sched['level_he']}. בממוצע {r_a:.4f} ₪/kWh בתקופה"}
        rest = []
        for k in ("chemicals", "membranes", "maintenance", "labour", "other"):
            per_month = [membranes_line(sum(c["ts"][:7] == m for c in cips), _frac(m)) if k == "membranes"
                         else other_line(k, m, _frac(m)) for m in mks]
            ln = dict(per_month[0], budget=sum(x["budget"] for x in per_month), actual=sum(x["actual"] for x in per_month))
            if k == "membranes":
                n, plan = sum(x["cip"] for x in per_month), sum(x["cip_plan"] for x in per_month)
                ln.update(cip=n, cip_plan=round(plan, 1),
                          basis=f"{n} ניקויי CIP מיומן האירועים של המתקן (בתכנון {plan:.1f}) × ₪{mem_a['cost_per_cip_ils']:,} לניקוי "
                                f"(מחיר לדוגמה), ועוד הפרשה להחלפה (לדוגמה)")
            rest.append(ln)
        lines = [energy] + rest
        for ln in lines:
            ln["budget"], ln["actual"] = round(ln["budget"]), round(ln["actual"])
            ln["variance"] = ln["actual"] - ln["budget"]
            ln["variance_pct"] = _pct(ln["variance"], ln["budget"])
            ln["source_he"] = SOURCE_HE[ln["source"]]
        energy["budget"], energy["actual"], energy["variance"] = er["budget"], er["actual"], er["variance"]
        energy["variance_pct"] = _pct(er["variance"], er["budget"])
        tb, ta = sum(x["budget"] for x in lines), sum(x["actual"] for x in lines)
        # links from the plant's own analytics to a line
        why: dict[str, list[str]] = {"energy": [
            f"ייצור {v_a:,.0f} m³ מול תכנון {v_b:,.0f} m³ ({_pct(v_a - v_b, v_b) or 0:+.1f}%)",
            f"אנרגיה סגולית {s_a:.3f} kWh/m³ מול {s_b:.2f} בתכנון",
            f"תעו\"ז לפי שעה ({', '.join(seasons)}): בממוצע {r_a:.4f} ₪/kWh, {_pct(k_peak, k_a) or 0:.0f}% מהצריכה בשעות פסגה. "
            f"בתקציב {r_b:.4f} ₪/kWh (הלוח {'פחות' if adj_pct < 0 else 'ועוד'} {abs(adj_pct):g}%, הנחה לדוגמה)"]}
        chem_why = []
        for f in intake:
            if p_start.date().isoformat() <= f["since"] <= p_end.date().isoformat():
                chem_why.append(f"ב-{_dm(date.fromisoformat(f['since']))} היה אירוע עכירות ביניקה (ממצא של ניתוח החריגות). "
                                "ייתכן שהוא קשור לצריכת הכימיקלים. כדאי לבדוק מול דוח הצריכה")
        why["chemicals"] = chem_why
        for ln in lines:
            ln["why"] = why.get(ln["key"], [])
        pu = pump_in(hks)
        if pu:
            pu["share_of_efficiency_pct"] = _pct(pu["ils_budget_rate"], er["efficiency"]) if er["efficiency"] > 0 else None
        return {"key": key, "label": label, "partial": partial, "from": p_start.isoformat(timespec="minutes"),
                "to": p_end.isoformat(timespec="minutes"), "days": round(hours / 24, 1), "lines": lines,
                "total": {"budget": tb, "actual": ta, "variance": ta - tb, "variance_pct": _pct(ta - tb, tb)},
                "energy": {**er, "v_actual": round(v_a), "v_plan": round(v_b), "sec_actual": round(s_a, 3), "sec_plan": s_b,
                           "kwh": round(k_a), "kwh_plan": round(k_b), "kwh_peak_pct": _pct(k_peak, k_a),
                           "rate_actual": round(r_a, 4), "rate_budget": round(r_b, 4), "budget_adj_pct": adj_pct,
                           "seasons_he": seasons,
                           "exact": {k: ex[k] for k in ("actual", "budget", "variance", "volume", "efficiency", "price")}},
                "pump": pu}

    periods = [period("all", "כל התקופה", months, start, end, False)]
    for m in months:
        y, mo = int(m[:4]), int(m[5:])
        m_start = max(start, datetime(y, mo, 1))
        m_last = min(end, datetime(y, mo, monthrange(y, mo)[1], 23))
        partial = cover[m] < _month_hours(y, mo)
        suffix = ((f" (עד {_dm(m_last)})" if m_last == end else f" (מ-{_dm(m_start)})") if partial else "")
        periods.append(period(m, MONTH_HE[mo - 1] + suffix, [m], m_start, m_last, partial) | {"month_he": MONTH_HE[mo - 1], "suffix": suffix})
    # whole shekels: the whole period is the sum of its months, so every total on the screen agrees to the shekel
    whole, mon = periods[0], periods[1:]
    for i, ln in enumerate(whole["lines"]):
        ln["budget"], ln["actual"] = sum(p["lines"][i]["budget"] for p in mon), sum(p["lines"][i]["actual"] for p in mon)
        ln["variance"] = ln["actual"] - ln["budget"]
        ln["variance_pct"] = _pct(ln["variance"], ln["budget"])
    for k in ("actual", "budget", "variance", "volume", "efficiency", "price"):
        whole["energy"][k] = sum(p["energy"][k] for p in mon)
    tb, ta = sum(p["total"]["budget"] for p in mon), sum(p["total"]["actual"] for p in mon)
    whole["total"] = {"budget": tb, "actual": ta, "variance": ta - tb, "variance_pct": _pct(ta - tb, tb)}

    # ---- forecast to year end
    other_keys = ("chemicals", "maintenance", "labour", "other")
    by_day: dict[str, list[str]] = {}
    for k in rows:
        by_day.setdefault(k[:10], []).append(k)
    full_days = [d for d, hs in sorted(by_day.items()) if len(hs) == 24]

    def day_rest(d: str) -> float:
        y, mo = int(d[:4]), int(d[5:7])
        dim = monthrange(y, mo)[1]
        rest = sum(ledger["lines"][k][mo - 1] for k in other_keys) / dim + mem_a["replacement_provision_monthly"] / dim
        return rest + mem_a["cost_per_cip_ils"] * sum(c["ts"][:10] == d for c in cips)

    day_kwh = {d: sum(rows[k][1] for k in by_day[d]) for d in full_days}
    day_oth = {d: day_rest(d) for d in full_days}
    blocks = [full_days[i - 7:i] for i in range(len(full_days), 6, -7)]  # from the end backwards, full weeks only
    rem = _hours(end + timedelta(hours=1), datetime(year, 12, 31, 23))
    rem_h: dict[str, int] = {}
    rem_r: dict[str, float] = {}  # sum of the table rates of the remaining hours, per month
    for h in rem:
        rem_h[_mk(h)] = rem_h.get(_mk(h), 0) + 1
        rem_r[_mk(h)] = rem_r.get(_mk(h), 0.0) + rate(h)["ils_kwh"]
    rem_days = len(rem) / 24
    rem_seasons = sorted({rate(h)["season_he"] for h in rem})
    all_p = periods[0]

    def en_budget_rem(m: str) -> int:
        return round(v_h * s_b * adj * rem_r[m])

    def oth_budget_rem(m: str) -> int:
        return round(rem_h[m] / _month_hours(int(m[:4]), int(m[5:])) * (
            sum(lines_b[k]["monthly"][int(m[5:]) - 1] for k in other_keys)
            + mem_b["plan_cip_per_month"] * mem_b["cost_per_cip_ils"] + mem_b["replacement_provision_monthly"]))

    budget_rem = {m: en_budget_rem(m) + oth_budget_rem(m) for m in rem_h}
    fc, fc_reason = None, None
    if len(blocks) < MIN_FORECAST_WEEKS:
        nb = len(blocks)
        have = "אין אף שבוע מלא של נתונים" if nb == 0 else "יש רק שבוע מלא אחד של נתונים" if nb == 1 else f"יש רק {nb} שבועות מלאים של נתונים"
        fc_reason = (f"אין תחזית: מאז {_dm(start)} {have}. קצב של פחות מ-{MIN_FORECAST_WEEKS} שבועות "
                     f"לא מספיק כדי למתוח אותו {rem_days:.0f} ימים עד 31.12, ולכן אין גם טווח. התחזית תופיע אחרי {MIN_FORECAST_WEEKS} שבועות מלאים.")
    elif rem:
        recent = blocks[:max(1, RUN_RATE_DAYS // 7)]

        def run(series: dict) -> dict:
            means = [statistics.mean(series[d] for d in b) for b in blocks]
            return {"point": statistics.mean(series[d] for b in recent for d in b), "low": min(means), "high": max(means)}

        kr, orr = run(day_kwh), run(day_oth)

        def rest_cost(which: str, with_other: bool) -> dict[str, int]:
            return {m: round(kr[which] / 24 * rem_r[m] + (orr[which] * rem_h[m] / 24 if with_other else 0)) for m in rem_h}

        def fcast(actual: int, with_other: bool, budget_span: int) -> dict:
            parts = {w: rest_cost(w, with_other) for w in ("point", "low", "high")}
            out = {"actual": actual, **{w: actual + sum(parts[w].values()) for w in parts}, "budget": budget_span}
            out["variance"] = out["point"] - out["budget"]
            out["variance_pct"] = _pct(out["variance"], out["budget"])
            return out

        tot_parts = {w: rest_cost(w, True) for w in ("point", "low", "high")}
        run_days = len(recent) * 7
        rem_rate = sum(rem_r.values()) / len(rem)
        fc = {"from": start.isoformat(timespec="minutes"), "from_label": _dm(start), "remaining_days": round(rem_days, 1),
              "weeks": len(blocks), "run_rate_days": run_days, "rate_remaining": round(rem_rate, 4), "seasons_remaining": rem_seasons,
              "run_rate": {"kwh_day": round(kr["point"]), "kwh_day_low": round(kr["low"]), "kwh_day_high": round(kr["high"]),
                           "other_day": round(orr["point"]), "other_day_low": round(orr["low"]), "other_day_high": round(orr["high"])},
              "total": fcast(all_p["total"]["actual"], True, all_p["total"]["budget"] + sum(budget_rem.values())),
              "energy": fcast(all_p["lines"][0]["actual"], False, all_p["lines"][0]["budget"] + sum(en_budget_rem(m) for m in rem_h)),
              "by_month": {m: {w: tot_parts[w][m] for w in tot_parts} for m in rem_h},
              "assumptions": [
                  f"התחזית מתחילה בתחילת החלון, {_dm(start)}.{start.year}, ולא ב-1 בינואר: לפני כן אין נתונים בהיסטוריון. "
                  f"בפועל עד {_dm(end)}: מה שחושב בטבלה.",
                  f"צריכה: ממוצע של {run_days} הימים המלאים האחרונים, {kr['point']:,.0f} kWh ליום, בעומס שווה בכל שעות היממה "
                  f"(כמו במתקן), כפול {rem_days:.1f} הימים שנשארו עד 31.12.",
                  f"מחיר: כל שעה שנשארה בתעריף שלה בלוח ({', '.join(rem_seasons)}), בממוצע {rem_rate:.4f} ₪/kWh. "
                  "בחורף שעות הפסגה 17:00 עד 22:00 בכל יום, גם בשישי ובשבת.",
                  f"טווח: השבוע הזול והשבוע היקר מבין {len(blocks)} השבועות המלאים בחלון, בצריכה ובשאר הסעיפים.",
                  "שאר הסעיפים: לפי הקצב של ספר החשבונות לדוגמה בשבועות האחרונים. אין כאן מודל, רק ממוצע, מינימום ומקסימום."]}

    # ---- months for the charts: the covered ones, then the rest of the year
    chart = []
    for p in periods[1:]:
        fm = (fc or {}).get("by_month", {}).get(p["key"])
        chart.append({"key": p["key"], "label": p["label"], "budget": p["total"]["budget"], "actual": p["total"]["actual"],
                      "forecast": fm["point"] if fm else None, "partial": p["partial"], "budget_rest": budget_rem.get(p["key"])})
    for m in rem_h:
        if m in cover:
            continue
        chart.append({"key": m, "label": MONTH_HE[int(m[5:]) - 1], "budget": budget_rem[m], "actual": None,
                      "forecast": fc["by_month"][m]["point"] if fc else None, "partial": False, "future": True})
    # cumulative cost at each month end; "today" is its own point, where the forecast starts from the actual
    cum, cb, ca = [], 0, 0
    f_run = None
    for c in chart:
        y, mo = int(c["key"][:4]), int(c["key"][5:])
        month_end = f"{monthrange(y, mo)[1]:02d}.{mo:02d}"
        if c["actual"] is not None:
            cb += c["budget"]
            ca += c["actual"]
            if c["key"] == _mk(end) and c.get("budget_rest") is not None:
                cum.append({"label": f"{_dm(end)} (היום)", "budget": round(cb), "actual": ca, "forecast": ca if fc else None,
                            "low": ca if fc else None, "high": ca if fc else None})
                f_run = {"forecast": ca, "low": ca, "high": ca}
            else:
                cum.append({"label": month_end, "budget": round(cb), "actual": ca, "forecast": None, "low": None, "high": None})
                continue
        if fc and c["key"] in fc["by_month"]:
            cb += c.get("budget_rest") if c["actual"] is not None else (c["budget"] or 0)
            f_run = f_run or {"forecast": ca, "low": ca, "high": ca}
            f = fc["by_month"][c["key"]]
            f_run = {"forecast": f_run["forecast"] + f["point"], "low": f_run["low"] + f["low"], "high": f_run["high"] + f["high"]}
            cum.append({"label": month_end, "budget": round(cb), "actual": None, **f_run})

    # ---- the biggest driver over the whole period
    e = all_p["energy"]
    drivers = [{"name": f"אנרגיה: {EFFECT_HE[k]}", "key": f"energy_{k}", "ils": e[k]} for k in ("volume", "efficiency", "price")]
    drivers += [{"name": ln["name"], "key": ln["key"], "ils": ln["variance"]} for ln in all_p["lines"][1:]]
    top = max(drivers, key=lambda x: abs(x["ils"]))

    # ---- which month the report is about: the latest with at least a week of data
    rep = next((p for p in reversed(periods[1:]) if p["days"] >= MIN_REPORT_DAYS), periods[-1])
    # ---- reconciliation, over the analysed window only: the hourly tool series against the historian's own totals
    hist = inp.get("historian") or {}
    recon = {"from": start.isoformat(timespec="minutes"), "to": inp["end"], "days": all_p["days"],
             "computed_m3": round(sum(r[0] for r in rows.values())), "computed_kwh": round(sum(r[1] for r in rows.values())),
             "historian_m3_run": round(hist.get("m3_run", 0)), "historian_kwh_run": round(hist.get("kwh_run", 0)),
             "historian_kwh_all": round(hist.get("kwh_all", 0))}
    recon["cip_kwh"] = recon["historian_kwh_all"] - recon["historian_kwh_run"]
    recon["kwh_diff_pct"] = _pct(recon["computed_kwh"] - recon["historian_kwh_run"], recon["historian_kwh_run"])
    recon["m3_diff"] = recon["computed_m3"] - recon["historian_m3_run"]
    jan1 = datetime(year, 1, 1)
    before = None
    if start > jan1:
        last_out = start - timedelta(hours=1)
        before = f"01.01 עד {_dm(last_out)}" + (f" בשעה {last_out:%H}:00" if last_out.hour != 23 else "")
    return {
        "available": True, "as_of": inp["end"], "year": year,
        "window": {"from": start.isoformat(timespec="minutes"), "to": inp["end"], "days": all_p["days"],
                   "label": f"{_dm(start)}.{start.year} עד {_dm(end)}.{end.year}", "before": before},
        "tariff": {"level_he": sched["level_he"], "how": TARIFF_HOW, "budget_adj_pct": adj_pct,
                   "rate_actual": all_p["energy"]["rate_actual"], "rate_budget": all_p["energy"]["rate_budget"],
                   "rates": {tariff.SEASON_HE[s]: v for s, v in sched["rates"].items()},
                   **{k: v for k, v in tariff.summary().items() if k in ("source", "updated", "not_included")}},
        "plan": {"m3_per_day": v_day, "sec_kwh_m3": s_b, "basis": eb.get("basis", ""), "note": budget.get("_note", "")},
        "ledger_note": ledger.get("_note", ""),
        "periods": periods, "chart": chart, "cumulative": cum, "forecast": fc, "forecast_reason": fc_reason,
        "driver": top, "drivers": drivers, "report_period": rep["key"], "reconciliation": recon,
    }


# ---------------------------------------------------------------- the report draft, from the numbers
def _effect(k: str, v: float) -> str:
    s = f"{EFFECT_HE[k]} {_sg(v)}"
    return s + " (פחות ייצור, לא חיסכון)" if k == "volume" and v < 0 else s


def report(view: dict, period_key: str | None = None) -> dict:
    p = next(x for x in view["periods"] if x["key"] == (period_key or view["report_period"]))
    t, e = p["total"], p["energy"]
    lines = {ln["key"]: ln for ln in p["lines"]}
    y = view["year"]
    period_he = f"{p['month_he']} {y}{p['suffix']}" if p.get("month_he") else view["window"]["label"]
    head = f"דוח עלויות תפעול: {period_he}"
    s = [f"סך העלות בתקופה {_ils(t['actual'])} מול תקציב {_ils(t['budget'])}: {_vs(t['variance'])}"
         + (f" ({abs(t['variance_pct'] or 0):.1f}%)." if t["variance"] else ".")]
    over = sorted([ln for ln in p["lines"] if ln["variance"] > 0], key=lambda x: -x["variance"])
    if over:
        s.append("הסעיפים מעל התקציב: " + ", ".join(f"{ln['name']} {_ils(ln['variance'])}" for ln in over[:3]) + ".")
    effs = sorted(((k, e[k]) for k in ("volume", "efficiency", "price")), key=lambda kv: -abs(kv[1]))
    s.append(f"אנרגיה: {_ils(e['actual'])} מול {_ils(e['budget'])}, {_vs(e['variance'])}. הפירוק: "
             + ", ".join(_effect(k, v) for k, v in effs) + f". הרכיב הגדול: {EFFECT_HE[effs[0][0]]}.")
    s.append(f"כמות: {e['v_actual']:,} m³ מול {e['v_plan']:,} m³ בתכנון. נצילות: {e['sec_actual']:.2f} kWh/m³ מול {e['sec_plan']:.2f} בתכנון. "
             f"מחיר: תעו\"ז רשמי לפי שעה, בממוצע {e['rate_actual']:.4f} ₪/kWh ({e['kwh_peak_pct'] or 0:.0f}% מהצריכה בשעות פסגה), "
             f"מול {e['rate_budget']:.4f} בתקציב. התקציב הניח תעריף נמוך ב-{abs(e['budget_adj_pct']):g}% מהלוח, הנחה לדוגמה.")
    if p.get("pump"):
        pu = p["pump"]
        s.append(f"ממצא אחזקה שמסביר חלק מהנצילות: משאבת הלחץ הגבוה בקו {pu['train']} צורכת יותר מהמודל שלה מאז "
                 f"{_dm(date.fromisoformat(pu['since']))}, בעלייה עד כ-{pu['pct_now']:.1f}%. בתקופה זה כ-{pu['kwh']:,} kWh עודפים, "
                 f"כ-{_ils(pu['ils'])} בתעריף לפי שעה. זו הערכה, והבדיקה בשטח אצל צוות האחזקה.")
    mem = lines.get("membranes")
    if mem:
        s.append(f"ממברנות: {mem['cip']} ניקויי CIP בתקופה מול {mem['cip_plan']} בתכנון.")
    if lines.get("chemicals", {}).get("why"):
        s.append(lines["chemicals"]["why"][0] + ".")
    fc = view.get("forecast")
    if fc:
        f = fc["total"]
        s.append(f"תחזית לתקופה {fc['from_label']} עד 31.12: {_ils(f['point'])} (טווח {_ils(f['low'])} עד {_ils(f['high'])}) "
                 f"מול תקציב {_ils(f['budget'])} לאותה תקופה, {_vs(f['variance'])}. הערכה לפי קצב, לא מודל.")
    elif view.get("forecast_reason"):
        s.append(view["forecast_reason"])
    s.append("אנרגיה: מההיסטוריון של המתקן, כל שעה בתעו\"ז הרשמי שלה, רכיב האנרגיה בלבד, בלי קיבולת ובלי מע\"מ. "
             "כימיקלים, אחזקה, כוח אדם ואחר: ספר חשבונות לדוגמה (סינתטי). התקציב סינתטי. המתקן מדומה.")
    return {"period": p["key"], "label": p["label"], "period_he": period_he, "title": head, "sentences": s,
            "text": head + "\n\n" + "\n".join(s), "as_of": view["as_of"], "ref": f"finance:{p['key']}@{view['as_of']}"}


# ---------------------------------------------------------------- CSV, safe to open in a spreadsheet
_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_NUMBER = re.compile(r"^-?\d+(\.\d+)?$")


def csv_cell(v) -> str:
    """A cell that a spreadsheet will not run: text that starts like a formula gets a leading quote.
    Plain numbers stay numbers (a negative variance is not a formula)."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v)
    return "'" + s if s.startswith(_FORMULA) and not _NUMBER.match(s) else s


def variance_csv(view: dict, period_key: str = "all") -> str:
    ps = view["periods"] if period_key == "every" else [x for x in view["periods"] if x["key"] == period_key]
    if not ps:
        raise LookupError("אין תקופה כזו")
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["תקופה", "מ-", "עד", "סעיף", "תקציב (₪)", "ביצוע (₪)", "סטייה (₪)", "סטייה (%)", "מקור", "בסיס החישוב"])
    for p in ps:
        for ln in p["lines"] + [{"name": "סה\"כ", **p["total"], "source_he": "", "basis": ""}]:
            w.writerow([csv_cell(x) for x in (p["label"], p["from"], p["to"], ln["name"], ln["budget"], ln["actual"], ln["variance"],
                                              ln["variance_pct"], ln["source_he"], ln["basis"])])
    return "﻿" + buf.getvalue()


# ---------------------------------------------------------------- one entry point, cached by plant hour
def _mtime(path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def view() -> dict:
    """The whole screen. Recomputed when the plant clock, the budget, the ledger or the tariff file change."""
    con = open_ro()
    try:
        end = latest_ts(con)
    finally:
        con.close()
    key = (str(current_path()), end, _mtime(BUDGET_PATH), _mtime(ACTUALS_PATH), str(tariff.PATH), _mtime(tariff.PATH))
    with _lock:
        if _cache.get("key") == key:
            return _cache["view"]
    v = compute(plant_inputs())
    if v.get("available"):
        v["report"] = report(v)
    with _lock:
        _cache.update(key=key, view=v)
    return v
