"""Blind test: can the plant analytics find faults it was not built for?

The weak spot of any simulated demo is circularity: the same person plants the faults
and writes the rules that find them. This test breaks that loop in three ways:

1. A separate fault generator injects faults of types the rules never heard of, on a
   random train, day and size: a seal leak (salt passage step), a feed-temperature
   sensor bias, a slow permeate flow-meter drift, a frozen pressure-drop transmitter,
   a slow feed-pressure transmitter drift. The three demo faults are switched off.
   The labels go to the scorer only.
2. A generic detector that knows nothing about fault types: PyOD's ECOD (an
   unsupervised outlier detector), a per-feature robust check, and a flatline check on
   every raw tag (a sensor that stopped moving), over residuals of normalized flow, salt passage,
   pressure drop, specific energy, recovery and two cross-checks (the two conductivity
   sensors, and the two trains' feed temperatures, which share one intake). It is
   fitted on the first 21 days of each run (commissioning), and its alarm threshold
   is set on separate fault-free runs, never on faulty ones.
3. The scorer compares alarms with the hidden labels: detected or not, delay, false
   alarms, and what the existing rules said on the same data.

python -m plant_copilot blind   ->  evals/blind_test.json
"""

from __future__ import annotations

import json
import random
import statistics
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

from . import analytics, config

FAULT_TYPES = ["salt_leak", "temp_sensor_bias", "flow_meter_drift", "dp_sensor_stuck", "pressure_sensor_drift"]
FEATURES = ["npf", "nsp", "dp", "sec", "recovery", "cond_sensor_gap", "feed_temp_gap"]
REF_DAYS, LAG_H, WIN_H, SMOOTH_H, DETECT_WINDOW_D, MIN_ALARM_H = 21, 24, 72, 6, 7, 6
TS, TRAIN, STATUS, QF, QP, PF, DP, CF, C1, C2, TEMP = range(11)
POWER = 12


# ---------------------------------------------------------------- fault generator (hidden labels)
def make_fault(rng: random.Random, kind: str, days: int) -> dict:
    return {"kind": kind, "train": rng.choice("AB"), "start_day": round(rng.uniform(30, days - 15), 2),
            "magnitude": {"salt_leak": rng.uniform(0.2, 0.4), "temp_sensor_bias": rng.uniform(1.5, 3.0),
                          "flow_meter_drift": rng.uniform(0.04, 0.08), "dp_sensor_stuck": 0.0,
                          "pressure_sensor_drift": rng.uniform(1.5, 3.0)}[kind]}


def hook_for(f: dict):
    """A measurement hook for the simulator: changes what the sensors report, not the plant."""
    stuck: dict = {}

    def hook(rows, d):
        if d < f["start_day"]:
            return rows
        out = []
        for r in rows:
            if r[TRAIN] != f["train"] or r[STATUS] != "RUN":
                out.append(r)
                continue
            r = list(r)
            age, m = d - f["start_day"], f["magnitude"]
            if f["kind"] == "salt_leak":
                r[C1], r[C2] = round(r[C1] * (1 + m), 1), round(r[C2] * (1 + m), 1)
            elif f["kind"] == "temp_sensor_bias":
                r[TEMP] = round(r[TEMP] + m, 2)
            elif f["kind"] == "flow_meter_drift":
                r[QP] = round(r[QP] * (1 - min(m, 0.02 * age)), 1)
            elif f["kind"] == "dp_sensor_stuck":
                r[DP] = stuck.setdefault("dp", r[DP])
            elif f["kind"] == "pressure_sensor_drift":
                r[PF] = round(r[PF] + min(m, 0.5 * age), 2)
            out.append(tuple(r))
        return out

    return hook


# ---------------------------------------------------------------- generic detector (no fault knowledge)
def _features(con) -> dict[str, list[tuple[str, np.ndarray]]]:
    import sqlite3

    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute("SELECT * FROM readings ORDER BY ts, train")]
    temp_by_ts: dict = {}
    for r in rows:
        if r["status"] == "RUN":
            temp_by_ts.setdefault(r["ts"], {})[r["train"]] = r["feed_temp"]
    out: dict[str, list] = {"A": [], "B": []}
    for r in rows:
        if r["status"] != "RUN" or not r["perm_flow"]:
            continue
        other = temp_by_ts.get(r["ts"], {}).get("B" if r["train"] == "A" else "A")
        out[r["train"]].append((r["ts"], np.array([
            analytics._npf(r), analytics._nsp(r), r["dp"], r["power_kw"] / r["perm_flow"],
            r["perm_flow"] / r["feed_flow"], r["perm_cond_1"] / max(r["perm_cond_2"], 1e-6) - 1,
            (r["feed_temp"] - other) if other is not None else 0.0]),
            np.array([r["perm_flow"], r["feed_pressure"], r["dp"], r["perm_cond_1"], r["perm_cond_2"],
                      r["feed_temp"], r["power_kw"]])))
    return out


def _residuals(series: list[tuple]) -> list[tuple]:
    """Each hour against the median of hours 24 to 96 before it (same segment), smoothed over 6 h.
    Hours within 4 days after a gap (a CIP) are skipped: a fresh baseline is needed."""
    out = []
    ts = [datetime.fromisoformat(s[0]) for s in series]
    X = np.array([s[1] for s in series])
    RAW = np.array([s[2] for s in series])
    seg_start = 0
    for i in range(len(series)):
        if i and (ts[i] - ts[i - 1]) > timedelta(hours=2):
            seg_start = i
        if i - seg_start < LAG_H + WIN_H:
            continue
        base = np.median(X[i - LAG_H - WIN_H:i - LAG_H], axis=0)
        now = np.median(X[max(seg_start, i - SMOOTH_H + 1):i + 1], axis=0)
        res = now.copy()
        ratio = slice(0, 5)
        res[ratio] = now[ratio] / np.where(base[ratio] == 0, 1e-9, base[ratio]) - 1
        res[5:] = now[5:] - base[5:] * 0  # sensor gaps are already differences
        roll_sd = RAW[max(seg_start, i - 11):i + 1].std(axis=0)  # 12 h variability of every raw tag
        out.append((series[i][0], res, roll_sd))
    return out


def detect(con, threshold: float | None = None) -> dict:
    """Unsupervised: fit ECOD on the first REF_DAYS of residuals, score the rest.
    Returns per-hour scores and, with a threshold, alarm events with the top feature."""
    from pyod.models.ecod import ECOD

    feats = _features(con)
    t0 = min(datetime.fromisoformat(s[0][0]) for s in feats.values() if s)
    res = {t: _residuals(s) for t, s in feats.items()}
    cut = t0 + timedelta(days=REF_DAYS)
    ref_items = [it for t in res for it in res[t] if datetime.fromisoformat(it[0]) < cut]
    ref = np.array([it[1] for it in ref_items])
    model = ECOD().fit(ref)
    mu, sd = ref.mean(axis=0), ref.std(axis=0) + 1e-9
    SD_ref = np.array([it[2] for it in ref_items])
    sd_typ = np.median(SD_ref, axis=0) + 1e-9
    # flatline check only on tags that never stand still in commissioning (learned, not hand-picked)
    moving = np.percentile(SD_ref / sd_typ, 1, axis=0) > 0.2

    def parts(X, SD):
        ecod = model.decision_function(X)
        maxz = np.abs((X - mu) / sd).max(axis=1)            # any single residual far out
        flat = 1.0 / (np.min((SD / sd_typ)[:, moving], axis=1) + 0.05) if moving.any() else np.zeros(len(X))
        return ecod, maxz, flat

    e_r, z_r, f_r = parts(ref, SD_ref)
    scale = [np.percentile(e_r, 99.9), np.percentile(z_r, 99.9), np.percentile(f_r, 99.9)]
    scored, events = {}, []
    for t, items in res.items():
        later = [it for it in items if datetime.fromisoformat(it[0]) >= cut]
        if not later:
            continue
        X = np.array([it[1] for it in later])
        e, z, f = parts(X, np.array([it[2] for it in later]))
        combined = np.maximum.reduce([e / scale[0], z / scale[1], f / scale[2]])
        which = np.argmax(np.vstack([e / scale[0], z / scale[1], f / scale[2]]), axis=0)
        scored[t] = [(it[0], float(v), (it[1] - mu) / sd if w != 2 else None)
                     for it, v, w in zip(later, combined, which)]
    if threshold is not None:
        events = alarms(scored, threshold)
    return {"t0": t0.isoformat(), "scores": scored, "events": events}


def alarms(scored: dict, threshold: float) -> list[dict]:
    """An alarm is at least MIN_ALARM_H consecutive hours above the threshold on one train."""
    events = []
    for t, items in scored.items():
        run = None
        for ts, v, z in items + [("", -1e9, None)]:
            if v > threshold:
                if run is None:
                    run = {"train": t, "start": ts, "end": ts, "hours": 0,
                           "top_feature": FEATURES[int(np.abs(z).argmax())] if z is not None else "flatline", "peak": v}
                run["end"], run["hours"], run["peak"] = ts, run["hours"] + 1, max(run["peak"], v)
            elif run:
                if run["hours"] >= MIN_ALARM_H:
                    events.append(run)
                run = None
    return events


# ---------------------------------------------------------------- calibration and scoring
def calibrate(seeds=(101, 102, 103, 104), days=90, target_per_30d: float = 0.5) -> float:
    """Threshold from fault-free runs only: the lowest one whose alarm rate meets the target."""
    from .simulator import build_history

    runs = []
    with tempfile.TemporaryDirectory() as d:
        for sd in seeds:
            sim = build_history(path=Path(d) / f"c{sd}.db", offline=True, days=days, seed=sd, planted=False)
            try:
                runs.append(detect(sim.con)["scores"])
            finally:
                sim.con.close()
    allv = np.array([v for sc in runs for items in sc.values() for _, v, _ in items])
    monitored = len(seeds) * (days - REF_DAYS)
    for q in np.linspace(90, 99.99, 400):
        th = float(np.percentile(allv, q))
        n = sum(len(alarms(sc, th)) for sc in runs)
        if 30 * n / monitored <= target_per_30d:
            return th
    return float(allv.max())


def _rules(con, days) -> list[dict]:
    import sqlite3

    con.row_factory = sqlite3.Row
    analytics._PUMP_CACHE.clear()  # each run is a different plant
    return analytics.anomalies(con, days=days - REF_DAYS).get("findings", [])


def run(runs_per_type: int = 4, days: int = 90, seed: int = 2026) -> dict:
    from .simulator import build_history

    rng = random.Random(seed)
    threshold = calibrate(days=days)
    cases = []
    with tempfile.TemporaryDirectory() as d:
        n = 0
        for kind in FAULT_TYPES:
            for _ in range(runs_per_type):
                n += 1
                f = make_fault(rng, kind, days)
                sim = build_history(path=Path(d) / f"b{n}.db", offline=True, days=days, seed=500 + n, planted=False,
                                    measure_hooks=[hook_for(f)])
                try:
                    det = detect(sim.con, threshold)
                    rules = _rules(sim.con, days)
                finally:
                    sim.con.close()
                start = datetime.fromisoformat(det["t0"]) + timedelta(days=f["start_day"])
                hit = [e for e in det["events"] if e["train"] == f["train"]
                       and start <= datetime.fromisoformat(e["start"]) <= start + timedelta(days=DETECT_WINDOW_D)]
                false = [e for e in det["events"] if e not in hit and not (
                    e["train"] == f["train"] and datetime.fromisoformat(e["start"]) >= start)]
                rule_hit = [x for x in rules if x.get("train") in (f["train"], "*")]
                cases.append({**f, "detected": bool(hit),
                              "delay_hours": round((datetime.fromisoformat(hit[0]["start"]) - start).total_seconds() / 3600)
                              if hit else None,
                              "top_feature": hit[0]["top_feature"] if hit else None,
                              "false_alarms": len(false),
                              "rules_flagged_train": bool(rule_hit), "rules_said": sorted({x["kind"] for x in rule_hit})})
    by = {k: {"runs": len(c), "detected": sum(x["detected"] for x in c),
              "rules_flagged": sum(x["rules_flagged_train"] for x in c),
              "median_delay_hours": statistics.median([x["delay_hours"] for x in c if x["delay_hours"] is not None])
              if any(x["detected"] for x in c) else None}
          for k in FAULT_TYPES for c in [[x for x in cases if x["kind"] == k]]}
    det_n = sum(x["detected"] for x in cases)
    fa = sum(x["false_alarms"] for x in cases)
    monitored_days = len(cases) * (days - REF_DAYS)
    return {
        "ran_at": time.strftime("%Y-%m-%d %H:%M"), "runs": len(cases), "days_per_run": days, "threshold": round(threshold, 3),
        "detected": det_n, "detection_rate_pct": round(100 * det_n / len(cases)),
        "rules_flagged_rate_pct": round(100 * sum(x["rules_flagged_train"] for x in cases) / len(cases)),
        "false_alarms": fa, "false_alarms_per_30_days": round(30 * fa / monitored_days, 2),
        "by_type": by, "cases": cases,
        "method": "fault types unknown to the rules, random train/day/size, labels hidden from the detector; "
                  "PyOD ECOD on residuals fitted on the first 21 days; threshold set on fault-free runs only",
        "caveat": "Still a simulated plant and simulated sensor faults. It tests that the generic detector is not tuned "
                  "to the planted faults; real-plant performance needs real data.",
    }


def main() -> dict:
    """Development set (seed 2026, the cases the detector design was iterated on) and a holdout
    (seed 9001, run once after the design was frozen). The holdout is the honest number."""
    dev = run(seed=2026)
    out = run(seed=9001)
    out["development_set"] = {k: dev[k] for k in ("runs", "detected", "detection_rate_pct", "false_alarms_per_30_days",
                                                   "rules_flagged_rate_pct")}
    out["note"] = ("Detector design was tuned on the development set (3 iterations). The headline numbers are from "
                   "the holdout, run once after the design was frozen.")
    (config.ROOT / "evals" / "blind_test.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"generic detector: {out['detected']}/{out['runs']} detected ({out['detection_rate_pct']}%), "
          f"{out['false_alarms_per_30_days']} false alarms per 30 days; existing rules flagged the train in "
          f"{out['rules_flagged_rate_pct']}%")
    for k, v in out["by_type"].items():
        print(f"  {k}: detected {v['detected']}/{v['runs']}, rules {v['rules_flagged']}/{v['runs']}, "
              f"median delay {v['median_delay_hours']} h")
    return out
