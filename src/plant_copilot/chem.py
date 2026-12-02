"""Chemicals, lab and membranes for the simulated plant. Deterministic code, no language model.

Three parts, each computed from the historian on request (nothing is stored):

1. Lab samples. A daily grab sample per train at 09:00, DERIVED from the simulated plant's own history:
   a pure function of the historian readings and a seed (the same history gives the same samples).
   - permeate conductivity (lab): the simulator's permeate value plus a lab error of about 2%. In the
     simulated plant sensor 1 carries that value and sensor 2 of train B carries a planted drift
     (simulator.DRIFT_DAY), so the lab sits with sensor 1 by construction. On a real plant the lab is an
     independent source; here it is synthetic, and the screen says so.
   - SDI15 of the RO feed and the lab turbidity of the RO feed: they follow the load on the media filters,
     taken as the intake turbidity of the 24 hours before the sample (mean and maximum). An intake event
     therefore raises the next morning's SDI and turbidity even if it ended before the sample.
   - boron in the permeate: an example feed boron times a passage that follows the measured salt passage.
   - free chlorine at the SBS dosing point (falls with temperature and organic load) and before the
     membranes (what is left after the plant's own SBS setpoint; below the detection limit when dosed).
2. Chemicals. Hourly dose = setpoint (mg/L) x RO feed flow (m3/h) / 1000 = kg/h, over the running hours
   of the window. The recommendation is a rule, shown as a rule: coagulant against intake turbidity (a
   dose curve), SBS against the last lab free chlorine (stoichiometric x safety factor), antiscalant
   against the measured recovery (concentration factor). CIP chemicals per clean, from the event log.
3. Membranes. Normalised salt rejection per day (analytics._nsp), every clean and the flow it recovered
   (analytics._npf), and a replacement outlook: a linear trend of normalised salt rejection to a stated
   threshold, with a significance test that allows for autocorrelated daily values. When the trend is not
   significant there is no forecast; when it is, the answer is a range in years, never a date.

Setpoints, prices, the dose curve and the limits are examples (data/chem_setpoints.json, chem_limits.json).
"""

from __future__ import annotations

import json
import math
import random
import statistics
import zlib
from bisect import bisect_right
from datetime import datetime, timedelta

from . import analytics as an
from . import config
from .historian import latest_ts, rows

LAB_SEED = 11
FEED_BORON_MG_L = 4.8  # example Mediterranean feed boron (synthetic generator constant)
REF_SALT_PASSAGE = 0.0045  # salt passage of a clean element in the simulated plant (boron model reference)
CHEM_IDS = ("antiscalant", "coagulant", "sbs")
_T95 = [(1, 12.71), (2, 4.30), (3, 3.18), (4, 2.78), (5, 2.57), (6, 2.45), (7, 2.36), (8, 2.31), (9, 2.26),
        (10, 2.23), (12, 2.18), (15, 2.13), (20, 2.09), (30, 2.04), (60, 2.00)]


def _l(s) -> str:
    """Isolate a left-to-right fragment (a number with its unit, a Latin term) inside a Hebrew sentence
    with Unicode LRI/PDI, so the browser does not reorder it around the Hebrew text."""
    return f"⁦{s}⁩"


def fmt(v, d: int = 2) -> str:
    return f"{v:,.{d}f}"


def _mg(v) -> str:
    return _l(f"{v:g} mg/L") if v is not None else "-"


def _load(name: str) -> dict:
    return json.loads((config.ROOT / "data" / name).read_text(encoding="utf-8"))


def limits() -> dict:
    return _load("chem_limits.json")


def setpoints() -> dict:
    return _load("chem_setpoints.json")


def _rng(seed: int, train: str, day: str) -> random.Random:
    # crc32, not hash(): Python salts str hashes per process, and the samples must not change between runs
    return random.Random(zlib.crc32(f"{seed}|{train}|{day}".encode()))


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s)


# ---------------------------------------------------------------- 1. lab samples
def lab_samples(con, train: str, since: str | None = None, until: str | None = None, seed: int = LAB_SEED) -> list[dict]:
    """Daily grab samples of one train, derived from its historian rows. Pure: no state, no clock."""
    lim = limits()
    hh = f"{int(lim.get('grab_hour', 9)):02d}"
    sbs_sp = setpoints()["chemicals"]["sbs"]["setpoint_mg_l"]
    stoich = setpoints()["chemicals"]["sbs"]["rule"]["stoich_mg_per_mg_cl2"]
    rs = rows(con, "SELECT ts, status, turbidity, feed_cond, perm_cond_1, perm_cond_2, feed_temp, feed_flow, perm_flow "
                   "FROM readings WHERE train=? ORDER BY ts", (train,))
    out = []
    for i, r in enumerate(rs):
        if r["ts"][11:13] != hh or (since and r["ts"] < since) or (until and r["ts"] > until):
            continue
        t = _ts(r["ts"])
        win = [x["turbidity"] for x in rs[max(0, i - 23): i + 1] if _ts(x["ts"]) > t - timedelta(hours=24)]
        if r["status"] != "RUN" or not r["feed_cond"] or not r["perm_cond_1"]:
            out.append({"ts": r["ts"], "train": train, "skipped": "הקו בניקוי CIP בשעת הדגימה"})
            continue
        g = _rng(seed, train, r["ts"][:10])
        t_mean, t_max = statistics.mean(win), max(win)
        lab = r["perm_cond_1"] * (1 + g.gauss(0, 0.02))
        sdi = min(6.5, max(0.5, 1.8 + 0.25 * t_mean + 0.25 * t_max + g.gauss(0, 0.12)))
        turb = 0.03 + 0.025 * t_mean + 0.025 * t_max + abs(g.gauss(0, 0.008))
        sp = r["perm_cond_1"] / r["feed_cond"]
        boron = FEED_BORON_MG_L * 0.16 * (sp / REF_SALT_PASSAGE) * (1 + g.gauss(0, 0.03))
        cl2_up = min(1.0, max(0.05, 0.45 - 0.015 * (r["feed_temp"] - 22) - 0.04 * (t_mean - 0.6) + g.gauss(0, 0.04)))
        cl2_mem = max(0.0, cl2_up - sbs_sp / stoich) + abs(g.gauss(0, 0.004))
        s = {"ts": r["ts"], "train": train,
             "perm_cond_lab": round(lab, 1), "sdi15": round(sdi, 1), "feed_turb_lab": round(turb, 3),
             "boron_perm": round(boron, 2), "cl2_sbs_point": round(cl2_up, 2), "cl2_membrane": round(cl2_mem, 3),
             "sensor_1": r["perm_cond_1"], "sensor_2": r["perm_cond_2"],
             "intake_turb_24h_max": round(t_max, 2), "feed_temp": r["feed_temp"]}
        s["gap_1_pct"] = round(100 * (s["sensor_1"] - s["perm_cond_lab"]) / s["perm_cond_lab"], 1)
        s["gap_2_pct"] = round(100 * (s["sensor_2"] - s["perm_cond_lab"]) / s["perm_cond_lab"], 1)
        s["over"] = [k for k, p in lim["parameters"].items() if p.get("max") is not None and s[k] > p["max"]]
        out.append(s)
    return out


def sensor_finding(samples: list[dict], train: str, detector: dict | None = None, cfg: dict | None = None) -> dict:
    """Which permeate conductivity sensor agrees with the lab. Shaped like analytics.anomalies findings."""
    cfg = cfg or limits()["sensor_vs_lab"]
    lim, n = cfg["gap_pct_limit"], cfg["samples"]
    ok = [s for s in samples if "perm_cond_lab" in s]
    if len(ok) < n:
        return {"train": train, "kind": "lab_short", "severity": "low", "title": "אין מספיק דגימות מעבדה להשוואה",
                "evidence": f"{len(ok)} דגימות בחלון, צריך לפחות {n}", "suggested_action": "להמתין לדגימות נוספות."}
    last = ok[-n:]
    m = {k: statistics.mean(s[f"gap_{k}_pct"] for s in last) for k in ("1", "2")}
    d = {k: statistics.mean(s[f"sensor_{k}"] - s["perm_cond_lab"] for s in last) for k in ("1", "2")}
    off = [k for k in ("1", "2") if abs(m[k]) > lim]
    seen = bool(detector)
    base = {"train": train, "samples": n, "gap_pct": {k: round(v, 1) for k, v in m.items()},
            "gap_us": {k: round(v) for k, v in d.items()}, "limit_pct": lim, "detector_saw_disagreement": seen}
    p1, p2, pl = _l(f"{abs(m['1']):.1f}%"), _l(f"{abs(m['2']):.1f}%"), _l(f"{lim:g}%")
    if not off:
        return base | {"kind": "lab_agrees", "severity": "low", "drifted": None,
                       "title": f"שני חיישני המוליכות בקו {train} תואמים את המעבדה",
                       "evidence": f"ב-{n} הדגימות האחרונות חיישן 1 בפער של {p1} מהמעבדה, וחיישן 2 בפער של {p2}, מתחת לסף של {pl}",
                       "suggested_action": "אין צורך בכיול. להמשיך בדגימה יומית."}
    if len(off) == 2:
        return base | {"kind": "lab_both_off", "severity": "medium", "drifted": "both",
                       "title": f"שני החיישנים בקו {train} רחוקים מהמעבדה",
                       "evidence": f"ב-{n} הדגימות האחרונות חיישן 1 בפער של {p1} מהמעבדה, וחיישן 2 בפער של {p2}",
                       "suggested_action": "לחזור על דגימת המעבדה ולבדוק את שני החיישנים."}
    k = off[0]
    o = "2" if k == "1" else "1"
    since = None
    for s in reversed(ok):  # the start of the current run of samples over the limit
        if abs(s[f"gap_{k}_pct"]) > lim:
            since = s["ts"][:10]
        else:
            break
    dus, pk, po = _l(f"{abs(d[k]):.0f} µS/cm"), _l(f"{abs(m[k]):.1f}%"), _l(f"{abs(m[o]):.1f}%")
    return base | {
        "kind": "lab_sensor_drift", "severity": "medium", "drifted": k, "since": since,
        "title": f"המעבדה מכריעה: חיישן {k} בקו {train} סטה",
        "evidence": (f"ב-{n} הדגימות האחרונות חיישן {k} {'גבוה' if d[k] > 0 else 'נמוך'} מהמעבדה ב-{dus}, שהם {pk}, "
                     f"וחיישן {o} בפער של {po} בלבד. הפער מעל {pl} מאז {since[8:10]}.{since[5:7]}"),
        "detector": ("גלאי החריגות ראה ששני החיישנים חלוקים, אבל לא יכול לדעת מי מהם צודק. המעבדה עונה על זה."
                     if seen else "גלאי החריגות עוד לא דיווח על פער בין החיישנים."),
        "suggested_action": f"כיול חיישן {k} מול דגימת מעבדה. עד אז להסתמך על חיישן {o}.",
    }


def lab_view(con, days: int = 30, seed: int = LAB_SEED) -> dict:
    end = _ts(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    lim = limits()
    found = an.anomalies(con, days=30)["findings"]  # once per request: it is the slowest call here
    det = {f["train"]: f for f in found if f["kind"] == "sensor_drift"}
    trains = {}
    for t in ("A", "B"):
        ss = lab_samples(con, t, since=since, seed=seed)
        ok = [s for s in ss if "perm_cond_lab" in s]
        trains[t] = {"samples": ss, "finding": sensor_finding(ss, t, det.get(t), lim["sensor_vs_lab"]),
                     "over_count": sum(1 for s in ok if s["over"]), "n": len(ok), "skipped": len(ss) - len(ok)}
    intake = [f for f in found if f["kind"] == "intake_event"]
    return {"as_of": end.isoformat(timespec="minutes"), "days": days, "grab_hour": lim.get("grab_hour", 9),
            "limits": lim["parameters"], "trains": trains, "intake_events": intake,
            "basis_note": "בהדגמה הזו דגימת המעבדה נבנית מהערך האמיתי של הסימולטור, שחיישן 1 נושא, ולכן ההכרעה כאן מובנית. "
                          "במתקן אמיתי המעבדה היא מדידה בלתי תלויה, וזה בדיוק מה שנותן לה את הכוח להכריע.",
            "note": "דגימות מעבדה מדומות: נגזרות מההיסטוריה של המתקן המדומה (פונקציה של הקריאות וזרע קבוע, בלי מצב שמור). "
                    "מוליכות המעבדה נבנית מערך התוצר של הסימולטור ועוד שגיאת מעבדה, ולכן ההתאמה לחיישן התקין מובנית כאן. "
                    "במתקן אמיתי המעבדה היא מקור בלתי תלוי. הגבולות לדוגמה."}


# ---------------------------------------------------------------- 2. chemicals
def curve_dose(curve: list[list[float]], x: float) -> float:
    """Piecewise linear dose curve, clamped at both ends."""
    pts = sorted(curve)
    if x <= pts[0][0]:
        return float(pts[0][1])
    if x >= pts[-1][0]:
        return float(pts[-1][1])
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return float(pts[-1][1])


def sbs_dose(rule: dict, cl2: float) -> float:
    return max(rule["min_mg_l"], rule["stoich_mg_per_mg_cl2"] * rule["safety_factor"] * cl2)


def antiscalant_dose(rule: dict, recovery: float) -> float:
    rec = min(max(recovery, 0.05), 0.9)
    return max(rule["min_mg_l"], rule["ref_dose_mg_l"] * (1 - rule["ref_recovery"]) / (1 - rec))


def recommend(chem: str, rule: dict, row: dict, cl2: float | None) -> float | None:
    if rule["kind"] == "curve":
        return curve_dose(rule["curve"], row["turbidity"])
    if rule["kind"] == "chlorine":
        return None if cl2 is None else sbs_dose(rule, cl2)
    if rule["kind"] == "recovery":
        return antiscalant_dose(rule, row["perm_flow"] / row["feed_flow"])
    raise ValueError(chem)


def _cl2_lookup(con, since: str, seed: int) -> dict:
    """Per train: (sample timestamps, free chlorine at the SBS point), for 'the last sample before this hour'."""
    early = (_ts(since) - timedelta(days=3)).isoformat(timespec="minutes")
    out = {}
    for t in ("A", "B"):
        ss = [s for s in lab_samples(con, t, since=early, seed=seed) if "cl2_sbs_point" in s]
        out[t] = ([s["ts"] for s in ss], [s["cl2_sbs_point"] for s in ss], ss)
    return out


def dosing(con, days: int = 30, seed: int = LAB_SEED) -> dict:
    """Consumption, cost and the rule-based recommendation per chemical over the last `days` days."""
    cfg = setpoints()
    end = _ts(latest_ts(con))
    since = (end - timedelta(days=days)).isoformat(timespec="minutes")
    # the window is (since, end]: exactly days x 24 hours
    run = rows(con, "SELECT ts, train, feed_flow, perm_flow, turbidity FROM readings "
                    "WHERE status='RUN' AND ts>? AND feed_flow>0 ORDER BY ts", (since,))
    perm_m3 = sum(r["perm_flow"] for r in run)
    feed_m3 = sum(r["feed_flow"] for r in run)
    covered_h = con.execute("SELECT COUNT(DISTINCT ts) FROM readings WHERE ts>?", (since,)).fetchone()[0] or 1
    cov_days = covered_h / 24.0
    scale = 30.0 / cov_days  # to a 30-day month, by the hours the history actually covers
    cl2 = _cl2_lookup(con, since, seed)
    chems = []
    for cid in CHEM_IDS:
        c = cfg["chemicals"][cid]
        sp, rule, price = c["setpoint_mg_l"], c["rule"], c["price_ils_kg"]
        # a rule that follows a slow lab value or the recovery becomes ONE fixed setpoint, sized for the worst hour
        # of the window; the coagulant curve follows the online turbidity hour by hour (a flow- and turbidity-paced dose)
        paced = rule["kind"] == "curve"
        act_kg = rec_kg = 0.0
        under_h = 0
        rec_max, basis = 0.0, None
        for r in run:
            cl = None
            if rule["kind"] == "chlorine":
                tss, vals, ss = cl2[r["train"]]
                i = bisect_right(tss, r["ts"])
                cl = vals[i - 1] if i else None
                if cl is not None and (basis is None or cl > basis["mg_l"]):
                    basis = {"mg_l": cl, "ts": ss[i - 1]["ts"], "train": r["train"]}
            rec = recommend(cid, rule, r, cl)
            if rec is None:  # no lab sample yet: count the setpoint, recommend nothing different
                rec = sp
            act_kg += sp * r["feed_flow"] / 1000.0
            rec_kg += rec * r["feed_flow"] / 1000.0
            under_h += rec > sp * 1.05
            rec_max = max(rec_max, rec)
        rec_avg = 1000.0 * rec_kg / feed_m3 if feed_m3 else None
        if paced:
            proposed = None
            prop_kg = rec_kg
            direction = "reduce" if rec_avg is not None and rec_avg < sp * 0.95 else \
                "increase" if rec_avg is not None and rec_avg > sp * 1.05 else "hold"
        else:
            proposed = math.ceil(rec_max * 20 - 1e-9) / 20  # up to the next 0.05 mg/L: never below the rule's worst hour
            prop_kg = proposed * feed_m3 / 1000.0
            direction = "reduce" if proposed < sp * 0.95 else "increase" if proposed > sp * 1.05 else "hold"
        diff_kg_m = (act_kg - prop_kg) * scale
        item = {
            "id": cid, "name": c["name"], "basis": c["basis"], "rule_he": c["rule_he"], "rule": rule,
            "setpoint_mg_l": sp, "price_ils_kg": price, "mode": "paced" if paced else "fixed",
            "proposed_mg_l": proposed,
            "recommended_avg_mg_l": round(rec_avg, 2) if rec_avg is not None else None,
            "recommended_max_mg_l": round(rec_max, 2),
            "actual_kg": round(act_kg, 1), "recommended_kg": round(rec_kg, 1), "proposed_kg": round(prop_kg, 1),
            "actual_kg_day": round(act_kg / cov_days, 1), "actual_kg_month": round(act_kg * scale),
            "actual_ils_month": round(act_kg * scale * price),
            "diff_kg_month": round(diff_kg_m), "diff_ils_month": round(diff_kg_m * price),
            "ils_per_m3": round(act_kg * price / perm_m3, 4) if perm_m3 else None,
            "hours_under_dosed": under_h, "hours": len(run), "direction": direction,
            "under_risk": c["under_risk"], "over_risk": c["over_risk"],
        }
        if cid == "sbs":
            latest = [cl2[t][2][-1] for t in ("A", "B") if cl2[t][2]]
            item["last_cl2"] = [{"train": s["train"], "ts": s["ts"], "mg_l": s["cl2_sbs_point"]} for s in latest]
            item["basis_cl2"] = basis
        chems.append(item)
    # CIP: chemicals per clean, from the event log
    cip_ev = rows(con, "SELECT ts, train FROM events WHERE type='CIP' AND ts>? ORDER BY ts", (since,))
    per = cfg["cip"]["per_clean_per_train"]
    n_cip = len(cip_ev)
    cip_items = [{"id": p["id"], "name": p["name"], "kg_per_clean": p["kg"], "price_ils_kg": p["price_ils_kg"],
                  "kg": p["kg"] * n_cip, "ils": round(p["kg"] * n_cip * p["price_ils_kg"])} for p in per]
    cip_ils = sum(x["ils"] for x in cip_items)
    per_clean_ils = sum(p["kg"] * p["price_ils_kg"] for p in per)
    dose_ils = sum(x["actual_kg"] * x["price_ils_kg"] for x in chems)
    total = dose_ils + cip_ils
    savings = [x for x in chems if x["direction"] == "reduce" and x["diff_ils_month"] > 0]
    best = max(savings, key=lambda x: x["diff_ils_month"], default=None)
    return {
        "as_of": end.isoformat(timespec="minutes"), "since": since, "days": days, "covered_hours": covered_h,
        "perm_m3": round(perm_m3), "feed_m3": round(feed_m3), "run_hours": len(run),
        "chemicals": chems,
        "cip": {"cleans": n_cip, "by_train": {t: sum(1 for e in cip_ev if e["train"] == t) for t in ("A", "B")},
                "events": [e["ts"] for e in cip_ev], "items": cip_items, "ils": cip_ils, "per_clean_ils": round(per_clean_ils),
                "ils_per_m3": round(cip_ils / perm_m3, 4) if perm_m3 else None},
        "total_ils": round(total), "ils_per_m3": round(total / perm_m3, 4) if perm_m3 else None,
        "ils_per_m3_month_note": f"{days} ימים, כל שעות הפעולה של שני הקווים",
        "largest_saving": {"id": best["id"], "name": best["name"], "ils_month": best["diff_ils_month"]} if best else None,
        "method": "מינון בפועל = נקודת העבודה (mg/L) × ספיקת ההזנה (m³/h) / 1000 = ק\"ג לשעה, בכל שעת פעולה. "
                  "SBS ו-Antiscalant: נקודת עבודה קבועה אחת, לפי הכלל בשעה הקשה בחלון (הכלור הגבוה, ה-recovery הגבוה). "
                  "Coagulant: מינון לפי עקומת העכירות בכל שעה. ההפרש לחודש הוא בין נקודת העבודה הנוכחית לשינוי המוצע עצמו, "
                  "מנורמל ל-30 ימים לפי השעות שבחלון.",
        "note": "נקודות עבודה, עקומת מינון ומחירים לדוגמה. ההמלצה היא כלל, לא מודל. שום דבר לא נשלח למשאבות המינון.",
    }


# ---------------------------------------------------------------- 3. membranes
def nsr_daily(con, train: str) -> list[dict]:
    """Normalised salt rejection (%), 25 C and design flux, daily mean of the running hours."""
    by: dict[str, list[float]] = {}
    for r in an._running(con, train):
        by.setdefault(r["ts"][:10], []).append(100 * (1 - an._nsp(r)))
    return [{"d": d, "v": round(statistics.mean(v), 4), "h": len(v)} for d, v in sorted(by.items()) if len(v) >= 6]


def cleanings(con, train: str) -> list[dict]:
    """Every CIP of the train in the history: normalised flow before and after, and what it recovered."""
    rs = an._running(con, train)
    tss = [r["ts"] for r in rs]
    start = rs[:48]
    startup = statistics.median(an._npf(r) for r in start) if len(start) >= 12 else None
    out = []
    for e in rows(con, "SELECT ts, note FROM events WHERE train=? AND type='CIP' ORDER BY ts", (train,)):
        i = bisect_right(tss, e["ts"])
        before, after = rs[max(0, i - 24): i], rs[i: i + 48]
        item = {"ts": e["ts"], "note": e["note"]}
        if len(before) < 12:
            item["status"] = "no_before"
        elif len(after) < 12:
            item["status"] = "in_progress"
        else:
            nb = statistics.mean(an._npf(r) for r in before)
            na = statistics.median(an._npf(r) for r in after)
            item.update(status="ok", npf_recovered_pct=round(100 * (na / nb - 1), 1),
                        nsr_before=round(100 * (1 - statistics.mean(an._nsp(r) for r in before)), 3),
                        nsr_after=round(100 * (1 - statistics.median(an._nsp(r) for r in after)), 3),
                        npf_after_vs_startup_pct=round(100 * (na / startup - 1), 1) if startup else None)
        out.append(item)
    return out


def _tcrit(dof: float) -> float:
    for d, t in _T95:
        if dof <= d:
            return t
    return 1.96


def trend_fit(xs: list[float], ys: list[float], threshold: float, min_points: int = 21,
              max_years: float | None = None) -> dict:
    """Linear trend of a falling quantity (normalised salt rejection) toward `threshold`.

    Daily values of a fouling plant are autocorrelated (a saw-tooth between cleans), so the standard error
    of the slope is widened by the lag-1 autocorrelation of the residuals: effective n = n(1-r1)/(1+r1).
    The trend counts only if the 95% interval of the slope is wholly below zero. The answer is then a
    range in years (slope +/- t*SE), never a date."""
    n = len(xs)
    if n < min_points:
        return {"status": "not_enough_data", "n": n,
                "statement": f"רק {n} ימים של נתונים. צריך לפחות {min_points} כדי לבדוק מגמה."}
    slope, icpt, r2 = an._linfit(xs, ys)
    res = [y - (icpt + slope * x) for x, y in zip(xs, ys)]
    mx = sum(xs) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    ss = sum(e * e for e in res)
    r1 = sum(a * b for a, b in zip(res, res[1:])) / ss if ss else 0.0
    r1 = min(max(r1, 0.0), 0.95)
    n_eff = max(2.0, n * (1 - r1) / (1 + r1))
    se = math.sqrt(ss / (n - 2) / sxx) * math.sqrt((n - 2) / max(n_eff - 2, 1.0)) if sxx and n > 2 else float("inf")
    dof = max(1.0, n_eff - 2)
    t = _tcrit(dof)
    now = statistics.mean(ys[-7:])
    gap = now - threshold
    out = {"n": n, "n_eff": round(n_eff, 1), "r1": round(r1, 2), "r2": round(r2, 2),
           "slope_per_year": round(slope * 365, 4), "ci_per_year": round(t * se * 365, 4) if math.isfinite(se) else None,
           "now": round(now, 3), "threshold": threshold, "history_days": round(xs[-1] - xs[0], 1),
           "fit": {"x0": xs[0], "y0": round(icpt + slope * xs[0], 4), "x1": xs[-1], "y1": round(icpt + slope * xs[-1], 4)}}
    if gap <= 0:
        return out | {"status": "below_threshold", "statement": "הערך כבר מתחת לסף ההחלפה. זה לא חיזוי: זה המצב היום."}
    hi = slope + t * se  # the least steep end of the 95% interval
    if not (slope < 0 and hi < 0):
        return out | {"status": "not_significant",
                      "statement": (f"אין מספיק היסטוריה כדי לחזות החלפה. המגמה היא {'ירידה' if slope < 0 else 'עלייה'} של "
                                    f"{abs(slope) * 365:.3f} נקודות אחוז לשנה, אבל טווח ה-{_l('95%')} שלה, {t * se * 365:.3f} לכל כיוון, "
                                    f"כולל אפס: אי אפשר להבחין בשינוי מעבר לרעש ולמחזורי הניקוי.")}
    fast = gap / (-(slope - t * se)) / 365
    slow = gap / (-hi) / 365
    # a slope that is only just significant gives a far end that runs away (0.5 to 17 years) and jumps from day
    # to day. That is not a forecast: say so instead of printing the range.
    if slow > 3 * fast or (max_years and slow > max_years):
        why = (f"הקצה הרחוק של הטווח ארוך פי {slow / fast:.0f} מהקצה הקרוב" if slow > 3 * fast
               else f"הקצה הרחוק של הטווח ארוך מאורך החיים המונח של הממברנות ({max_years:g} שנים)")
        return out | {"status": "undetermined", "years_low": round(fast, 2), "years_high": round(slow, 2),
                      "statement": (f"לא ניתן לקבוע מההיסטוריה הזו. יש ירידה מובהקת, אבל היא חלשה מדי ביחס לרעש: {why}. "
                                    f"צריך היסטוריה ארוכה יותר, או נתוני ממברנות מהספק.")}
    # no false precision: whole months under two years, half years above; the low end down, the high end up
    if slow < 2:
        lo, up, unit = max(1, math.floor(fast * 12)), max(1, math.ceil(slow * 12)), "חודשים"
    else:
        lo, up, unit = max(0.5, math.floor(fast * 2) / 2), math.ceil(slow * 2) / 2, "שנים"
    conf = "בינוני" if out["r2"] > 0.5 and slow <= 2 * fast else "נמוך"
    return out | {"status": "range", "years_low": round(fast, 2), "years_high": round(slow, 2), "confidence": conf,
                  "range_text": f"{lo:g} עד {up:g} {unit}",
                  "statement": (f"בקצב הירידה הנוכחי, הסף יושג בעוד {lo:g} עד {up:g} {unit}, בטווח של {_l('95%')}. "
                                f"ביטחון {conf}: {round(out['history_days'])} ימי היסטוריה בלבד. זה לא תאריך החלפה.")}


def membranes(con) -> dict:
    cfg = setpoints()["membranes"]
    thr = cfg["replace_below_nsr_pct"]
    end = _ts(latest_ts(con))
    trains = {}
    for t in ("A", "B"):
        ser = nsr_daily(con, t)
        if ser:
            d0 = _ts(ser[0]["d"])
            xs = [(_ts(p["d"]) - d0).days for p in ser]
            fit = trend_fit(xs, [p["v"] for p in ser], thr, max_years=cfg["assumed_life_years"])
            fit["fit_dates"] = [ser[0]["d"], ser[-1]["d"]]
        else:
            fit = {"status": "not_enough_data", "n": 0, "statement": "אין נתוני פעולה."}
        cl = cleanings(con, t)
        done = [c for c in cl if c.get("status") == "ok"]
        trains[t] = {
            "series": ser, "outlook": fit, "cleanings": cl, "cleanings_count": len(cl),
            "avg_recovered_pct": round(statistics.mean(c["npf_recovered_pct"] for c in done), 1) if done else None,
            "nsr_now": round(statistics.mean(p["v"] for p in ser[-7:]), 3) if ser else None,
            "status_now": an._status_now(con, t),
        }
    since = (end - timedelta(days=30)).isoformat(timespec="minutes")
    m3 = rows(con, "SELECT SUM(perm_flow) m3 FROM readings WHERE ts>=?", (since,))[0]["m3"] or 0
    year_m3 = m3 / 30 * 365
    fleet = 2 * cfg["elements_per_train"]
    fleet_ils = fleet * cfg["price_ils_per_element"]
    per_year = fleet_ils / cfg["assumed_life_years"]
    return {
        "as_of": end.isoformat(timespec="minutes"), "threshold_nsr_pct": thr, "rule_he": cfg["replace_rule_he"],
        "trains": trains,
        "provision": {"elements": fleet, "price_ils_per_element": cfg["price_ils_per_element"],
                      "fleet_ils": fleet_ils, "life_years": cfg["assumed_life_years"],
                      "ils_per_year": round(per_year), "m3_per_year": round(year_m3),
                      "ils_per_m3": round(per_year / year_m3, 4) if year_m3 else None,
                      "note": "הפרשה = מחיר כל האלמנטים / אורך חיים מונח / ייצור שנתי (לפי 30 הימים האחרונים). "
                              "מחיר ואורך חיים לדוגמה; אורך החיים הוא הנחה, לא חיזוי מהנתונים."},
        "history_note": "90 ימים של היסטוריה קצרים לחיזוי של שנים. לכן התוצאה היא טווח, או 'אין מספיק היסטוריה', ואף פעם לא תאריך.",
        "method": "דחיית מלחים מתוקנת = 1 פחות מעבר המלחים המתוקן ל-25°C ולספיקה (אותו נרמול כמו בכלי האנליטיקה), "
                  "ממוצע יומי. מגמה לינארית, עם תיקון לאוטוקורלציה של הערכים היומיים.",
    }


# ---------------------------------------------------------------- all together
def overview(con, days: int = 30, seed: int = LAB_SEED) -> dict:
    lab = lab_view(con, days, seed)
    dz = dosing(con, days, seed)
    mb = membranes(con)
    worse = min(((t, v["nsr_now"]) for t, v in mb["trains"].items() if v["nsr_now"] is not None),
                key=lambda x: x[1], default=(None, None))
    over = sum(v["over_count"] for v in lab["trains"].values())
    n = sum(v["n"] for v in lab["trains"].values())
    return {
        "as_of": lab["as_of"], "days": days,
        "kpis": {"lab_over": over, "lab_samples": n, "chem_ils_per_m3": dz["ils_per_m3"],
                 "largest_saving": dz["largest_saving"], "worse_train": worse[0], "worse_nsr": worse[1]},
        "lab": lab, "dosing": dz, "membranes": mb,
    }


def proposal(con, chemical: str, days: int = 30) -> dict:
    """A dosing change as a request for the approvals center. Nothing is sent to a dosing pump."""
    if chemical not in CHEM_IDS:
        raise KeyError(chemical)
    dz = dosing(con, days)
    c = next(x for x in dz["chemicals"] if x["id"] == chemical)
    if c["direction"] == "hold":
        what = c["proposed_mg_l"] if c["mode"] == "fixed" else c["recommended_avg_mg_l"]
        raise ValueError(f"אין שינוי מינון להציע: המינון לפי הכלל ({_mg(what)}) קרוב לנקודת העבודה ({_mg(c['setpoint_mg_l'])})")
    to = c["proposed_mg_l"]  # None for the coagulant: the proposal is the curve itself
    verb = "הורדה" if c["direction"] == "reduce" else "העלאה"
    if c["mode"] == "fixed":
        title = f"{verb} של נקודת העבודה של {_l(c['name'])}: מ-{_mg(c['setpoint_mg_l'])} ל-{_mg(to)}"
    else:
        title = f"מינון {_l(c['name'])} לפי עקומת עכירות במקום נקודה קבועה של {_mg(c['setpoint_mg_l'])}"
    saving = "חיסכון" if c["diff_kg_month"] > 0 else "תוספת"
    ev = [f"מינון בפועל: {_mg(c['setpoint_mg_l'])} {_l(c['basis'])} לפי ספיקת ההזנה, {_l(fmt(c['actual_kg_day'], 1) + ' kg/day')}"]
    if c["mode"] == "fixed" and chemical == "sbs" and c.get("basis_cl2"):
        b = c["basis_cl2"]
        ev.append(f"נקודת העבודה המוצעת היא הכלל בכלור הגבוה ביותר בחלון: {_mg(b['mg_l'])} בקו {b['train']} "
                  f"(דגימה מ-{b['ts'][8:10]}.{b['ts'][5:7]}), מעוגל למעלה ל-{_mg(to)}")
    elif c["mode"] == "fixed":
        ev.append(f"נקודת העבודה המוצעת היא הכלל בשעה הקשה בחלון ({_mg(c['recommended_max_mg_l'])}), מעוגל למעלה ל-{_mg(to)}")
    else:
        ev.append(f"לפי העקומה: ממוצע {_mg(c['recommended_avg_mg_l'])} ב-{dz['days']} הימים, ועד {_mg(c['recommended_max_mg_l'])} "
                  f"באירוע עכירות")
    ev += [f"ההפרש בין נקודת העבודה הנוכחית לשינוי המוצע: {abs(c['diff_kg_month']):,} ק\"ג ו-{abs(c['diff_ils_month']):,} ₪ לחודש "
           f"({saving}, הערכה במחיר לדוגמה של {c['price_ils_kg']:g} ₪ לק\"ג)",
           f"הכלל: {c['rule_he']}"]
    if chemical == "sbs":
        ev += [f"כלור חופשי בנקודת ההזרקה בקו {x['train']}: {_mg(x['mg_l'])} (דגימת המעבדה האחרונה, {x['ts'][8:10]}.{x['ts'][5:7]})"
               for x in c.get("last_cl2", [])]
    if c["hours_under_dosed"]:
        ev.append(f"{c['hours_under_dosed']} שעות פעולה שבהן הכלל ביקש יותר מנקודת העבודה הנוכחית")
    risk_txt = c["under_risk"] if c["direction"] == "reduce" else c["over_risk"]
    return {
        "kind": "dosing", "ref": f"dosing:{chemical}", "title": title,
        "request": (f"{title}. {c['rule_he']}. הסיכון בשינוי: {risk_txt} "
                    "אחרי אישור, המפעיל מעדכן את נקודת העבודה בחדר הבקרה ועוקב אחרי דגימות המעבדה בימים הבאים."),
        "evidence": ev, "risk": "גבוה" if chemical == "sbs" and c["direction"] == "reduce" else "בינוני",
        "affected": ["קו A", "קו B", f"משאבת מינון {_l(c['name'])}"],
        "action": "אחרי אישור: עדכון נקודת העבודה בידי מפעיל בחדר הבקרה. ה-Hub לא שולח דבר למשאבת המינון.",
        "chemical": chemical, "from_mg_l": c["setpoint_mg_l"], "to_mg_l": to,
        "diff_ils_month": c["diff_ils_month"], "diff_kg_month": c["diff_kg_month"], "under_risk": c["under_risk"],
    }
