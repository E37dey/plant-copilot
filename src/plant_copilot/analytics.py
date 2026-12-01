"""Plant KPIs, membrane fouling forecast and anomaly detection.

Everything here is deterministic Python over the historian. The language model
never computes a number: it calls these functions and explains the result.

Normalization (ASTM D4516 style, from measured tags only, vendor formulas):
- TCF: FilmTec piecewise, exp(2640(1/298 - 1/T)) at 25 C and above, 3020 below
  (Dow FILMTEC Tech Manual, Form 609-02057);
- osmotic pressure from the measured feed conductivity and temperature
  (TDS ~ 0.69 x conductivity, van 't Hoff), times the log-mean concentration factor
  ln(1/(1-R))/R at the measured recovery (Hydranautics normalization note), times the
  FilmTec polarization factor exp(0.7 x element recovery) for 7 elements per vessel;
- NDP = feed pressure - half the pressure drop - osmotic pressure (permeate ~ 0 bar);
- normalized permeate flow (NPF) = flow / (TCF x NDP);
- normalized salt passage (NSP) = salt passage corrected to 25 C and to flux.
Nothing is imported from the simulator: the simulator's "truth" uses a different
temperature formula and its own polarization, so normalization error is real here too.
The analytics does not know the simulator's constants (pump efficiency, ERD,
concentration polarization): the pump model is learned from a healthy
reference window, so detection has to cope with model error, as on a real plant.

Each train is compared with its own state right after its last clean (median of
the first 48 running hours), the way operators decide on a CIP, and also with
its start-up state, to track irreversible fouling. CIP limits (OM-3.1):
NPF -10%, pressure drop +15%, NSP +10%.
"""

from __future__ import annotations

import math
import sqlite3
import statistics
from datetime import datetime, timedelta

from .historian import latest_ts, rows

ELEMENTS_PER_VESSEL = 7


def tcf(temp_c: float) -> float:
    """FilmTec temperature correction factor (1.0 at 25 C)."""
    k = 2640.0 if temp_c >= 25.0 else 3020.0
    return math.exp(k * (1.0 / 298.15 - 1.0 / (273.15 + temp_c)))


def _polarization(rec: float) -> float:
    """FilmTec concentration polarization factor exp(0.7 Y), Y = recovery of one element."""
    y_el = 1.0 - (1.0 - rec) ** (1.0 / ELEMENTS_PER_VESSEL)
    return math.exp(0.7 * y_el)

FIT_DAYS = 14  # trend window for the CIP forecast (days since the last clean, at most)
NPF_DROP_LIMIT = 10.0  # % drop of normalized permeate flow that calls for a CIP
NDP_RISE_LIMIT = 15.0  # % rise of normalized pressure drop that calls for a CIP
NSP_RISE_LIMIT = 10.0  # % rise of normalized salt passage that calls for a CIP
REFERENCE_DAYS = 21    # commissioning window used to learn the pump model


def _osmotic(r: dict) -> float:
    rec = (r["perm_flow"] / r["feed_flow"]) if r["feed_flow"] else 0.45
    rec = min(max(rec, 0.05), 0.7)
    pi_feed = 0.000795 * 0.69 * r["feed_cond"] * (273.15 + r["feed_temp"]) / 298.15
    return pi_feed * (-math.log(1 - rec) / rec) * _polarization(rec)


def _ndp(r: dict) -> float:
    return r["feed_pressure"] - r["dp"] / 2.0 - _osmotic(r)


def _npf(r: dict) -> float:
    """Permeate flow normalized to 25 C and unit net driving pressure."""
    return r["perm_flow"] / (tcf(r["feed_temp"]) * max(_ndp(r), 0.1))


def _nsp(r: dict) -> float:
    """Salt passage normalized to 25 C and to flux (salt flux is roughly flux-independent)."""
    sp = r["perm_cond_1"] / r["feed_cond"]
    return sp / tcf(r["feed_temp"]) * (r["perm_flow"] / 180.0)


def kpis(r: dict) -> dict:
    """KPIs for one running reading. SEC is for the RO section (HP pump, ERD, booster)."""
    q = r["perm_flow"] or 0.0
    return {
        "recovery_pct": round(100 * q / r["feed_flow"], 1) if r["feed_flow"] else None,
        "salt_rejection_pct": round(100 * (1 - r["perm_cond_1"] / r["feed_cond"]), 2) if r["feed_cond"] else None,
        "sec_kwh_m3": round(r["power_kw"] / q, 2) if q else None,
        "feed_pressure_bar": r["feed_pressure"],
        "dp_bar": r["dp"],
        "perm_flow_m3h": q,
        "feed_temp_c": r["feed_temp"],
        "turbidity_ntu": r["turbidity"],
    }


def _running(con, train: str, since: str | None = None, until: str | None = None) -> list[dict]:
    sql = "SELECT * FROM readings WHERE train=? AND status='RUN'"
    args: list = [train]
    if since:
        sql += " AND ts>=?"; args.append(since)
    if until:
        sql += " AND ts<=?"; args.append(until)
    return rows(con, sql + " ORDER BY ts", tuple(args))


def _status_now(con, train: str) -> str | None:
    r = con.execute("SELECT status FROM readings WHERE train=? AND ts=?", (train, latest_ts(con))).fetchone()
    return r[0] if r else None


def last_cip_end(con, train: str) -> str | None:
    """First running hour after the most recent completed CIP."""
    r = con.execute("SELECT MAX(ts) FROM readings WHERE train=? AND status='CIP'", (train,)).fetchone()[0]
    if not r:
        return None
    return con.execute("SELECT MIN(ts) FROM readings WHERE train=? AND status='RUN' AND ts>?", (train, r)).fetchone()[0]


def _baseline(con, train: str, start: str | None, strict: bool = True) -> dict | None:
    """Reference values: median of the first 48 running hours after `start` (a clean,
    or the start of history). Strict: fewer than 12 hours -> None, never an old baseline."""
    rs = _running(con, train, since=start)[:48]
    if len(rs) < 12:
        if strict:
            return None
        rs = _running(con, train)[:48]
        if not rs:
            return None
    return {"npf": statistics.median(_npf(r) for r in rs), "dp": statistics.median(r["dp"] for r in rs),
            "nsp": statistics.median(_nsp(r) for r in rs), "since": rs[0]["ts"]}


def _segment_start(con, train: str) -> str | None:
    """Start of the current run segment: after the last CIP, or the start of history."""
    return last_cip_end(con, train) or (_running(con, train)[:1] or [{"ts": None}])[0]["ts"]


def plant_status(con: sqlite3.Connection, train: str | None = None) -> dict:
    """Current state of each train, with KPIs and health versus the last clean."""
    ts = latest_ts(con)
    out = {"as_of": ts, "trains": []}
    for t in ([train] if train else ["A", "B"]):
        r = rows(con, "SELECT * FROM readings WHERE train=? AND ts=?", (t, ts))
        if not r:
            continue
        r = r[0]
        item = {"train": t, "status": r["status"], "sea_source": r["sea_source"], "wave_m": r["wave_m"]}
        if r["status"] == "RUN":
            item.update(kpis(r))
            base = _baseline(con, t, _segment_start(con, t))
            if base:
                recent = _running(con, t)[-6:]
                item["npf_change_pct"] = round(100 * (statistics.mean(_npf(x) for x in recent) / base["npf"] - 1), 1)
                item["dp_change_pct"] = round(100 * (statistics.mean(x["dp"] for x in recent) / base["dp"] - 1), 1)
                item["nsp_change_pct"] = round(100 * (statistics.mean(_nsp(x) for x in recent) / base["nsp"] - 1), 1)
            else:
                item["note"] = "פחות מ-12 שעות מאז הניקוי: ערכי הבסיס עוד נאספים."
        else:
            item["note"] = "הקו בניקוי CIP."
        cip = last_cip_end(con, t)
        if cip:
            item["hours_since_cip"] = int((datetime.fromisoformat(ts) - datetime.fromisoformat(cip)).total_seconds() // 3600)
        out["trains"].append(item)
    try:  # the status must say what is open, or a model fills the silence with "all is fine"
        an = anomalies(con, days=30)
        seen, opened = set(), []
        for f in an.get("findings", []):
            if (f.get("train"), f.get("kind")) not in seen:
                seen.add((f.get("train"), f.get("kind")))
                opened.append({"train": f.get("train"), "kind": f.get("kind"), "title": f.get("title"),
                               "severity": f.get("severity")})
        out["open_anomalies"] = opened
    except Exception:
        out["open_anomalies"] = None
    if out.get("open_anomalies"):
        out["note"] = f"יש {len(out['open_anomalies'])} חריגות פתוחות; פרטים בכלי anomalies."
    return out


METRICS = {
    "sec_kwh_m3": "AVG(CASE WHEN perm_flow>0 THEN power_kw/perm_flow END)",
    "feed_pressure_bar": "AVG(feed_pressure)",
    "dp_bar": "AVG(dp)",
    "perm_cond": "AVG(perm_cond_1)",
    "salt_rejection_pct": "AVG(100.0*(1-perm_cond_1/feed_cond))",
    "recovery_pct": "AVG(100.0*perm_flow/feed_flow)",
    "feed_temp_c": "AVG(feed_temp)",
    "turbidity_ntu": "AVG(turbidity)",
    "power_kw": "AVG(power_kw)",
    "production_m3": "SUM(perm_flow)",
}


def trend(con, metric: str, train: str = "A", days: int = 30, bucket: str = "day") -> dict:
    """Daily (or hourly) series of one metric for one train. Running hours only."""
    if metric == "npf_pct":
        return npf_series(con, train, days)
    if metric not in METRICS:
        raise ValueError(f"unknown metric {metric!r}. Known: {', '.join(list(METRICS) + ['npf_pct'])}")
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    key = "substr(ts,1,10)" if bucket == "day" else "substr(ts,1,13)"
    rs = rows(con, f"SELECT {key} AS t, {METRICS[metric]} AS v FROM readings WHERE train=? AND status='RUN' AND ts>=? GROUP BY t ORDER BY t",
              (train, since))
    return {"metric": metric, "train": train, "bucket": bucket,
            "points": [{"t": r["t"], "v": round(r["v"], 3) if r["v"] is not None else None} for r in rs]}


def npf_series(con, train: str, days: int = 30) -> dict:
    """Normalized permeate flow, % of the post-clean baseline, per 6 hours."""
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    rs = _running(con, train, since=since)
    cips = [r["ts"] for r in rows(con, "SELECT ts FROM events WHERE train=? AND type='CIP' ORDER BY ts", (train,))]
    points, bucket = [], []
    base = None
    seg_start = None
    for r in rs:
        seg = max([c for c in cips if c <= r["ts"]], default=None)
        if seg != seg_start or base is None:
            seg_start = seg
            base = _baseline(con, train, last_run_after(con, train, seg) if seg else None, strict=False)
        bucket.append(r)
        if len(bucket) == 6 and base:
            v = statistics.mean(_npf(x) for x in bucket)
            points.append({"t": bucket[-1]["ts"], "v": round(100 * v / base["npf"], 2)})
            bucket = []
    return {"metric": "npf_pct", "train": train, "bucket": "6h", "points": points,
            "cips": [c for c in cips if c >= since]}


def last_run_after(con, train: str, ts: str) -> str | None:
    return con.execute("SELECT MIN(ts) FROM readings WHERE train=? AND status='RUN' AND ts>? ",
                       (train, ts)).fetchone()[0]


def _linfit(xs: list[float], ys: list[float]) -> tuple[float, float, float]:
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx if sxx else 0.0
    icpt = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (icpt + slope * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1 - ss_res / ss_tot if ss_tot else 0.0
    return slope, icpt, r2


def fouling_forecast(con, train: str = "A") -> dict:
    """When will this train need a CIP? Linear trend of normalized flow, pressure
    drop and salt passage since the last clean, extrapolated to the CIP limits.
    Also reports irreversible fouling: NPF after the clean versus start-up."""
    if _status_now(con, train) == "CIP":
        return {"train": train, "status": "cleaning", "note": "הקו בניקוי CIP עכשיו. החיזוי יתחדש אחרי 3 ימי פעולה."}
    start = _segment_start(con, train)
    base = _baseline(con, train, start)
    rs = _running(con, train, since=start)
    if not base or len(rs) < 72:
        return {"train": train, "status": "not_enough_data", "hours_running_since_cip": len(rs),
                "note": "צריך לפחות 3 ימי פעולה אחרי הניקוי האחרון כדי לחזות."}
    t0 = datetime.fromisoformat(rs[0]["ts"])
    recent = rs[-24 * FIT_DAYS:]
    xs = [(datetime.fromisoformat(r["ts"]) - t0).total_seconds() / 86400 for r in recent]
    series = {
        "npf": ([100 * (_npf(r) / base["npf"] - 1) for r in recent], NPF_DROP_LIMIT, True, "ירידת ספיקה מתוקנת"),
        "dp": ([100 * (r["dp"] / base["dp"] - 1) for r in recent], NDP_RISE_LIMIT, False, "עליית הפרש לחצים"),
        "nsp": ([100 * (_nsp(r) / base["nsp"] - 1) for r in recent], NSP_RISE_LIMIT, False, "עליית מעבר מלחים מתוקן"),
    }
    fits, cands = {}, []
    for k, (ys, limit, falling, label) in series.items():
        slope, icpt, r2 = _linfit(xs, ys)
        now = statistics.mean(ys[-6:])
        resid = statistics.pstdev([y - (icpt + slope * x) for x, y in zip(xs, ys)]) if len(xs) > 2 else 0.0
        fits[k] = {"now": now, "slope": slope, "r2": r2, "resid": resid, "label": label}
        if falling and slope < -1e-4:
            cands.append((max(0.0, (-limit - now) / slope), k))
        elif not falling and slope > 1e-4:
            cands.append((max(0.0, (limit - now) / slope), k))
    startup = _baseline(con, train, None)
    now_ts = datetime.fromisoformat(rs[-1]["ts"])
    out = {
        "train": train, "last_clean_ended": last_cip_end(con, train), "baseline_from": base["since"],
        "npf_change_pct": round(fits["npf"]["now"], 1), "dp_change_pct": round(fits["dp"]["now"], 1),
        "nsp_change_pct": round(fits["nsp"]["now"], 1),
        "npf_trend_pct_per_day": round(fits["npf"]["slope"], 3), "dp_trend_pct_per_day": round(fits["dp"]["slope"], 3),
        "fit_r2": {k: round(v["r2"], 2) for k, v in fits.items()},
        "irreversible_npf_loss_pct": _irreversible(base, startup),
        "limits": {"npf_drop_pct": NPF_DROP_LIMIT, "dp_rise_pct": NDP_RISE_LIMIT, "nsp_rise_pct": NSP_RISE_LIMIT},
        "days_of_data": round(xs[-1] - xs[0], 1),
        "method": "linear fit of up to 14 days since the last clean; normalized to 25 C and measured feed salinity",
    }
    if not cands:
        out.update(status="no_trend", note="אין מגמת התלכלכות ברורה כרגע.")
        return out
    days, driver = min(cands)
    f = fits[driver]
    spread = 2 * f["resid"] / abs(f["slope"]) if f["slope"] else 0
    out.update(
        status="ok", days_to_cip=round(days, 1), cip_due=(now_ts + timedelta(days=days)).strftime("%Y-%m-%d"),
        window=[(now_ts + timedelta(days=max(0, days - spread))).strftime("%Y-%m-%d"),
                (now_ts + timedelta(days=days + spread)).strftime("%Y-%m-%d")],
        driver=f["label"],
        confidence="high" if f["r2"] > 0.7 else "medium" if f["r2"] > 0.4 else "low",
    )
    return out


def _irreversible(base: dict, startup: dict | None) -> float | str | None:
    """NPF after the last clean versus the start of history. Below the normalization
    error (about 5% across a season) it is reported as not measurable yet."""
    if not startup or base["since"] == startup["since"]:
        return None
    loss = round(100 * (1 - base["npf"] / startup["npf"]), 1)
    return loss if loss >= 5 else "בתוך שגיאת הנרמול (פחות מ-5%)"


_PUMP_CACHE: dict = {}


def pump_model(con, train: str) -> dict | None:
    """Learn power = a*hydraulic_in - b*hydraulic_return + c*permeate from the first
    REFERENCE_DAYS of history (commissioning period, pump known healthy).
    Least squares on the measured tags; no plant constants are assumed."""
    import numpy as np

    first = con.execute("SELECT MIN(ts) FROM readings").fetchone()[0]
    key = (first, train)
    if key in _PUMP_CACHE:
        return _PUMP_CACHE[key]
    until = (datetime.fromisoformat(first) + timedelta(days=REFERENCE_DAYS)).isoformat(timespec="minutes")
    rs = _running(con, train, since=first, until=until)
    if len(rs) < 100:
        return None
    X = np.array([[r["feed_flow"] * r["feed_pressure"] / 36.0,
                   -(r["feed_flow"] - r["perm_flow"]) * (r["feed_pressure"] - r["dp"]) / 36.0,
                   r["perm_flow"]] for r in rs])
    y = np.array([r["power_kw"] for r in rs])
    coef, *_ = np.linalg.lstsq(X, y, rcond=None)
    pred = X @ coef
    model = {"coef": coef.tolist(), "reference_until": until,
             "fit_rmse_pct": round(float(np.sqrt(np.mean(((y - pred) / y) ** 2)) * 100), 2)}
    _PUMP_CACHE[key] = model
    return model


def _rolling_ratio(con, train: str, since: str) -> list[tuple[str, float]]:
    """Measured power over the learned pump model, per day (1.0 = as commissioned)."""
    m = pump_model(con, train)
    if not m:
        return []
    a, b_, c = m["coef"]
    by_day: dict[str, list[float]] = {}
    for r in _running(con, train, since=since):
        pred = (a * r["feed_flow"] * r["feed_pressure"] / 36.0
                - b_ * (r["feed_flow"] - r["perm_flow"]) * (r["feed_pressure"] - r["dp"]) / 36.0
                + c * r["perm_flow"])
        if pred > 0:
            by_day.setdefault(r["ts"][:10], []).append(r["power_kw"] / pred)
    return [(d, statistics.mean(v)) for d, v in sorted(by_day.items())]


def anomalies(con, days: int = 30) -> dict:
    """Rule-based checks. Each finding carries its evidence and needs a human."""
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    found = []

    # 1. Pump efficiency: measured power above the physics model, sustained.
    for t in ("A", "B"):
        ratio = _rolling_ratio(con, t, (end - timedelta(days=max(days, 45))).isoformat(timespec="minutes"))
        if len(ratio) >= 3:
            # Reference is the pump model itself (ratio 1.0 = performs as designed), not an earlier
            # window of data: a fault older than the window must not become the new normal.
            ref = 1.0
            last = statistics.mean(v for _, v in ratio[-3:])
            excess = 100 * (last / ref - 1)
            if excess > 3:
                start = next((d for d, v in ratio if 100 * (v / ref - 1) > 1.5), ratio[-3][0])
                found.append({
                    "train": t, "kind": "pump_efficiency", "severity": "high" if excess > 6 else "medium",
                    "title": "ירידה בנצילות משאבת הלחץ הגבוה",
                    "evidence": f"הספק בפועל גבוה ב-{excess:.1f}% ממודל המשאבה שנלמד בתקופת ההרצה, בלחץ ובספיקה זהים, החל מ-{start}",
                    "since": start,
                    "impact": f"כ-{excess:.1f}% יותר אנרגיה לכל קוב",
                    "cost_estimate": _energy_cost(con, t, excess, end),
                    "suggested_action": "בדיקת רעידות ומיסבים במשאבה, ובדיקת התקן להשבת אנרגיה (ERD).",
                })

    # 2. Redundant sensors disagree.
    for t in ("A", "B"):
        rs = rows(con, "SELECT substr(ts,1,10) d, AVG(perm_cond_2-perm_cond_1) gap, AVG(perm_cond_1) c1 FROM readings "
                       "WHERE train=? AND status='RUN' AND ts>=? GROUP BY d ORDER BY d", (t, since))
        bad = [r for r in rs if r["c1"] and abs(r["gap"]) / r["c1"] > 0.04]
        if len(bad) >= 2:
            last = rs[-1]
            found.append({
                "train": t, "kind": "sensor_drift", "severity": "medium",
                "title": "סטייה בין שני חיישני המוליכות בתוצר",
                "evidence": f"חיישן 2 מראה {last['gap']:+.0f} µS/cm מול חיישן 1 ({100*last['gap']/last['c1']:+.1f}%), במשך {len(bad)} ימים",
                "since": bad[0]["d"],
                "impact": "החלטות על איכות התוצר עלולות להתבסס על חיישן לא מכויל",
                "suggested_action": "כיול חיישן 2 מול דגימת מעבדה. עד אז להסתמך על חיישן 1.",
            })

    # 3. Sudden jumps in turbidity (intake events), robust z-score on daily max.
    rs = rows(con, "SELECT substr(ts,1,10) d, MAX(turbidity) m FROM readings WHERE ts>=? GROUP BY d ORDER BY d",
              ((end - timedelta(days=max(days, 60))).isoformat(timespec="minutes"),))
    vals = [r["m"] for r in rs]
    if len(vals) > 10:
        med = statistics.median(vals)
        mad = statistics.median(abs(v - med) for v in vals) or 0.05
        for r in rs:
            z = (r["m"] - med) / (1.4826 * mad)
            if z > 6 and r["d"] >= since[:10]:
                found.append({
                    "train": "*", "kind": "intake_event", "severity": "medium",
                    "title": "אירוע עכירות ביניקה",
                    "evidence": f"עכירות מרבית {r['m']:.1f} NTU ביום {r['d']} מול חציון {med:.1f}",
                    "since": r["d"],
                    "impact": "האצת התלכלכות הממברנות. כדאי לבדוק את המסננים והמינון בטיפול המקדים.",
                    "suggested_action": "בדיקת SDI ומצב מסנני הטיפול המקדים, ומעקב אחרי הפרש הלחצים.",
                })

    order = {"high": 0, "medium": 1, "low": 2}
    found.sort(key=lambda x: order[x["severity"]])
    return {"as_of": end.isoformat(timespec="minutes"), "window_days": days, "count": len(found),
            "findings": found,
            "note": "ממצאים מבוססי כללים. כל ממצא דורש אימות של איש תפעול לפני פעולה."}


def events(con, train: str | None = None, days: int = 90, kind: str | None = None) -> list[dict]:
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    sql, args = "SELECT ts, train, type, note, operator FROM events WHERE ts>=?", [since]
    if train:
        sql += " AND (train=? OR train='*')"; args.append(train)
    if kind:
        sql += " AND type=?"; args.append(kind)
    return rows(con, sql + " ORDER BY ts DESC", tuple(args))


def production_summary(con, days: int = 7) -> dict:
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    r = rows(con, "SELECT SUM(perm_flow) m3, SUM(power_kw) kwh, SUM(CASE WHEN status='CIP' THEN 1 ELSE 0 END) cip_h, "
                  "COUNT(*) h FROM readings WHERE ts>=?", (since,))[0]
    return {"days": days, "production_m3": round(r["m3"] or 0), "energy_kwh": round(r["kwh"] or 0),
            "sec_kwh_m3": round((r["kwh"] or 0) / r["m3"], 2) if r["m3"] else None,
            "availability_pct": round(100 * (1 - (r["cip_h"] or 0) / r["h"]), 1) if r["h"] else None}



# ---------------------------------------------------------------- business view
def _energy_cost(con, train: str, excess_pct: float, end: datetime) -> dict:
    """Extra energy of a pump that works harder than its model, in kWh and in shekels.
    The tariff is an example (config), shown as such: the site replaces it with its own."""
    from . import config

    since = (end - timedelta(days=7)).isoformat(timespec="minutes")
    r = rows(con, "SELECT AVG(power_kw) p FROM readings WHERE train=? AND status='RUN' AND ts>=?", (train, since))[0]
    kw = r["p"] or 0.0
    extra_kwh_day = kw * 24 * excess_pct / (100 + excess_pct)
    return {"extra_kwh_per_day": round(extra_kwh_day), "tariff_ils_per_kwh": config.ENERGY_TARIFF_ILS_KWH,
            "ils_per_month": round(extra_kwh_day * 30 * config.ENERGY_TARIFF_ILS_KWH, -2),
            "note": "הערכה: אנרגיה עודפת לפי מודל המשאבה, כפול תעריף לדוגמה. להחליף בתעריף של המתקן."}


def _permit() -> dict:
    from . import config

    import json as _json
    return _json.loads(config.PERMIT_PATH.read_text(encoding="utf-8"))


def concession_status(con, days: int = 7) -> dict:
    """Water delivered against the (example) committed volume, and whether the next two
    CIPs would overlap: cleaning both trains at once drops production below the commitment."""
    c = _permit()["concession"]
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    m3 = rows(con, "SELECT SUM(perm_flow) m3 FROM readings WHERE ts>=?", (since,))[0]["m3"] or 0
    per_day = m3 / days
    fa, fb = fouling_forecast(con, "A"), fouling_forecast(con, "B")
    overlap = windows = None
    if fa.get("cip_due") and fb.get("cip_due"):  # the planned dates: within 2 days of each other = same week trouble
        overlap = abs((datetime.fromisoformat(fa["cip_due"]) - datetime.fromisoformat(fb["cip_due"])).days) < 2
    if fa.get("window") and fb.get("window"):  # the uncertainty ranges: overlap only means "watch it"
        a0, a1 = (datetime.fromisoformat(x) for x in fa["window"])
        b0, b1 = (datetime.fromisoformat(x) for x in fb["window"])
        windows = a0 <= b1 and b0 <= a1
    from .simulator import CIP_HOURS, DESIGN_PERM

    one_train_day = DESIGN_PERM * 24
    return {
        "model": c["model"], "committed_m3_per_day": c["committed_m3_per_day"], "days": days,
        "delivered_m3_per_day": round(per_day), "delivered_pct": round(100 * per_day / c["committed_m3_per_day"], 1),
        "status": "ok" if per_day >= c["committed_m3_per_day"] else "below_commitment",
        "next_cip": {"A": fa.get("cip_due"), "B": fb.get("cip_due")},
        "cip_windows_overlap": overlap, "uncertainty_ranges_overlap": windows,
        "both_trains_cip_day_m3": round(2 * one_train_day * (1 - CIP_HOURS / 24)),
        "advice": ("מועדי הניקוי הצפויים של שני הקווים קרובים: לתכנן אותם בהפרש של יומיים לפחות, כדי לא לרדת מתחת להתחייבות."
                   if overlap else "מועדי הניקוי הצפויים לא חופפים." + (" טווחי אי-הוודאות כן חופפים, ולכן כדאי לעקוב כל שבוע."
                                                                      if windows else "")),
        "note": c["note"] + " הכמות המחייבת כאן לדוגמה.",
    }


def permit_check(con, days: int = 30) -> dict:
    """Brine discharge against the (example) discharge permit: current values, hours over the
    limit, and how many days until the trend reaches it. An early warning for the environment
    officer; the tool changes nothing in the plant."""
    perm = _permit()["discharge_permit"]
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    out = {"permit": perm["id"], "days": days, "trains": [], "note": "היתר לדוגמה. הבדיקה מתריעה בלבד, ולא משנה דבר במתקן."}
    for t in ("A", "B"):
        rs = rows(con, "SELECT ts, feed_flow, perm_flow, feed_cond, perm_cond_1 FROM readings "
                       "WHERE train=? AND status='RUN' AND ts>=? ORDER BY ts", (t, since))
        if len(rs) < 24:
            continue
        brine = []
        for r in rs:
            qb = r["feed_flow"] - r["perm_flow"]
            if qb <= 0:
                continue
            cb = (r["feed_cond"] * r["feed_flow"] - r["perm_cond_1"] * r["perm_flow"]) / qb
            brine.append((r["ts"], qb, cb))
        lim_c, lim_q = perm["brine_conductivity_uScm_max"], perm["brine_flow_m3h_per_train_max"]
        over_c = sum(1 for _, _, c in brine if c > lim_c)
        over_q = sum(1 for _, q, _ in brine if q > lim_q)
        daily: dict = {}
        for ts, _, c in brine:
            daily.setdefault(ts[:10], []).append(c)
        days_list = sorted(daily)
        ys = [statistics.mean(daily[d]) for d in days_list]
        xs = list(range(len(ys)))
        slope, icpt, _ = _linfit(xs, ys) if len(ys) >= 5 else (0.0, ys[-1], 0.0)
        now_c = statistics.mean(c for _, _, c in brine[-24:])
        days_to_limit = round((lim_c - now_c) / slope, 1) if slope > 0 and now_c < lim_c else None
        pct = 100 * now_c / lim_c
        status = "breach" if now_c > lim_c else "warning" if pct >= perm["warn_at_pct_of_limit"] or (
            days_to_limit is not None and days_to_limit < 14) else "ok"
        out["trains"].append({
            "train": t, "brine_conductivity_uScm_now": round(now_c), "limit_uScm": lim_c, "pct_of_limit": round(pct, 1),
            "trend_uScm_per_day": round(slope, 1), "days_to_limit": days_to_limit,
            "brine_flow_m3h_now": round(statistics.mean(q for _, q, _ in brine[-24:]), 1), "flow_limit_m3h": lim_q,
            "hours_over_conductivity_limit": over_c, "hours_over_flow_limit": over_q, "status": status,
            "method": "מוליכות התמלחת מחושבת ממאזן מסה: הזנה פחות תוצר, לחלק בספיקת התמלחת",
        })
    out["status"] = max((x["status"] for x in out["trains"]), key=["ok", "warning", "breach"].index, default="no_data")
    return out


# ---------------------------------------------------------------- one pump, five signals
PUMP_TAG = {"A": "P-101", "B": "P-102"}


def pump_telemetry(con, train: str = "A", days: int = 10) -> dict:
    """Daily signals of one high-pressure pump against its commissioning baseline (the first
    REFERENCE_DAYS of history): specific energy, discharge pressure, flow, vibration, bearing
    temperature. This is condition monitoring, not a remaining-life prediction."""
    first = con.execute("SELECT MIN(ts) FROM readings").fetchone()[0]
    ref_until = (datetime.fromisoformat(first) + timedelta(days=REFERENCE_DAYS)).isoformat(timespec="minutes")
    end = datetime.fromisoformat(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    cols = {"sec": "power_kw/perm_flow", "pressure": "feed_pressure", "flow": "feed_flow",
            "vib": "vib_mm_s", "bearing": "bearing_temp_c", "power": "power_kw"}
    sel = ", ".join(f"AVG({v}) {k}" for k, v in cols.items())
    base = rows(con, f"SELECT {sel} FROM readings WHERE train=? AND status='RUN' AND ts<=?", (train, ref_until))[0]
    daily = rows(con, f"SELECT substr(ts,1,10) d, {sel} FROM readings WHERE train=? AND status='RUN' AND ts>=? "
                      "GROUP BY d ORDER BY d", (train, since))
    last24 = rows(con, f"SELECT {sel} FROM readings WHERE train=? AND status='RUN' AND ts>=?",
                  (train, (end - timedelta(hours=24)).isoformat(timespec="minutes")))[0]
    run_h = rows(con, "SELECT COUNT(*) n FROM readings WHERE train=? AND status='RUN'", (train,))[0]["n"]
    nd = {"sec": 2, "pressure": 1, "flow": 0, "vib": 2, "bearing": 1, "power": 0}
    out = {"train": train, "tag": PUMP_TAG.get(train, train), "days": days, "baseline_until": ref_until[:10],
           "run_hours": run_h, "series": {k: [{"d": r["d"], "v": round(r[k], nd[k])} for r in daily if r[k] is not None]
                                          for k in cols},
           "now": {}, "note": "ניטור מצב מול קו בסיס מתקופת ההרצה. לא חיזוי של אורך חיים שנותר."}
    for k in cols:
        if last24[k] is None or not base[k]:
            continue
        out["now"][k] = {"value": round(last24[k], nd[k]), "baseline": round(base[k], nd[k]),
                         "change_pct": round(100 * (last24[k] / base[k] - 1), 1),
                         "delta": round(last24[k] - base[k], nd[k])}
    vib = out["now"].get("vib", {}).get("value")
    # ISO 10816-3 style zones for a large pump on a rigid foundation (illustrative thresholds)
    out["vib_zone"] = None if vib is None else "A" if vib < 2.3 else "B" if vib < 4.5 else "C" if vib < 7.1 else "D"
    return out
