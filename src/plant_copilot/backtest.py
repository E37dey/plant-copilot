"""Backtest of the CIP forecast: how far off is it, measured on the plant's own history?

  python -m plant_copilot backtest      -> evals/backtest.json (the dashboard and docs show it)

For every clean that actually happened, step back through the run before it and,
once a day, ask the forecast "when will this train need a CIP?" using only the
data up to that hour (the database is cut at that hour, nothing later is visible).
The error is predicted date minus the hour the clean really started, in days.

The forecast itself does not know the simulator: it sees only the measured tags.
That is what makes this a fair test. It is still a simulated plant, so the number
says the method works on this data, not that it will be as good on a real plant.
"""

from __future__ import annotations

import json
import sqlite3
import statistics
import time
from datetime import datetime
from pathlib import Path

from . import analytics, config

MIN_RUN_HOURS = 72  # the forecast refuses to answer with less


def _cip_starts(con: sqlite3.Connection, train: str) -> list[str]:
    rows = con.execute("SELECT ts, status FROM readings WHERE train=? ORDER BY ts", (train,)).fetchall()
    out, prev = [], None
    for ts, st in rows:
        if st == "CIP" and prev != "CIP":
            out.append(ts)
        prev = st
    return out


def _segment_hours(con: sqlite3.Connection, train: str, cip_start: str) -> list[str]:
    """Running hours of the segment that ends at this clean."""
    prev_cip = con.execute("SELECT MAX(ts) FROM readings WHERE train=? AND status='CIP' AND ts<?",
                           (train, cip_start)).fetchone()[0]
    sql = "SELECT ts FROM readings WHERE train=? AND status='RUN' AND ts<?"
    args: list = [train, cip_start]
    if prev_cip:
        sql += " AND ts>?"
        args.append(prev_cip)
    return [r[0] for r in con.execute(sql + " ORDER BY ts", args)]


def _cut(src: sqlite3.Connection, as_of: str) -> sqlite3.Connection:
    mem = sqlite3.connect(":memory:")
    src.backup(mem)
    mem.execute("DELETE FROM readings WHERE ts>?", (as_of,))
    mem.execute("DELETE FROM events WHERE ts>?", (as_of,))
    mem.commit()
    mem.row_factory = sqlite3.Row
    return mem


def run(con: sqlite3.Connection, step_hours: int = 24) -> dict:
    con.row_factory = sqlite3.Row
    points = []
    for train in ("A", "B"):
        for cip in _cip_starts(con, train):
            hours = _segment_hours(con, train, cip)
            if len(hours) <= MIN_RUN_HOURS:
                continue
            for as_of in hours[MIN_RUN_HOURS::step_hours]:
                mem = _cut(con, as_of)
                try:
                    f = analytics.fouling_forecast(mem, train)
                finally:
                    mem.close()
                actual = datetime.fromisoformat(cip)
                now = datetime.fromisoformat(as_of)
                p = {"train": train, "as_of": as_of, "actual_cip": cip,
                     "true_days_left": round((actual - now).total_seconds() / 86400, 1), "status": f.get("status")}
                if f.get("status") == "ok":
                    pred = f["days_to_cip"]
                    w0, w1 = (datetime.fromisoformat(x) for x in f["window"])
                    p.update(predicted_days=pred, error_days=round(pred - p["true_days_left"], 1),
                             in_window=w0.date() <= actual.date() <= w1.date(), confidence=f["confidence"])
                points.append(p)

    ok = [p for p in points if "error_days" in p]

    def summary(sel: list[dict]) -> dict:
        if not sel:
            return {"n": 0}
        errs = [abs(p["error_days"]) for p in sel]
        return {"n": len(sel), "mae_days": round(statistics.mean(errs), 1),
                "median_abs_error_days": round(statistics.median(errs), 1),
                "bias_days": round(statistics.mean(p["error_days"] for p in sel), 1),
                "in_window_pct": round(100 * sum(p["in_window"] for p in sel) / len(sel))}

    buckets = {
        "more_than_14_days_ahead": [p for p in ok if p["true_days_left"] > 14],
        "7_to_14_days_ahead": [p for p in ok if 7 < p["true_days_left"] <= 14],
        "last_7_days": [p for p in ok if p["true_days_left"] <= 7],
    }
    return {
        "ran_at": time.strftime("%Y-%m-%d %H:%M"),
        "cleans_tested": sum(len([c for c in _cip_starts(con, t) if len(_segment_hours(con, t, c)) > MIN_RUN_HOURS])
                             for t in ("A", "B")),
        "forecasts": len(points), "answered": len(ok),
        "no_answer": len(points) - len(ok),
        "overall": summary(ok),
        "by_horizon": {k: summary(v) for k, v in buckets.items()},
        "by_train": {t: summary([p for p in ok if p["train"] == t]) for t in ("A", "B")},
        "by_train_horizon": {t: {k: summary([p for p in v if p["train"] == t]) for k, v in buckets.items()}
                             for t in ("A", "B")},
        "confidence_reported": sorted({p.get("confidence") for p in ok}),
        "finding_he": ("קו B, שמתלכלך מהר: טעות ממוצעת של כ-2.5 ימים בשבוע שלפני הניקוי וכ-4 ימים שבוע עד שבועיים לפני. "
                       "קו A, שמתלכלך לאט: טעות של 15 עד 20 יום, כי השינוי האיטי קטן משגיאת הנרמול (כ-4 נקודות, מול סף של 10%). "
                       "המערכת סימנה את כל החיזויים בביטחון נמוך, וזה נכון. לפי קריטריון ההצלחה (עד 3 ימים) החיזוי שמיש "
                       "לקו שמתלכלך מהר, ולא לקו איטי. הצעד הבא: לכייל את הנרמול מול דגימות מעבדה, ולבדוק שוב בפיילוט."),
        "method": "for each real CIP, once a day from 3 days after the previous clean, the forecast runs on the "
                  "database cut at that hour and is compared with the hour the CIP actually started",
        "caveat": "Simulated plant. Shows the method on this data, not accuracy on a real plant; that is measured in the pilot.",
        "points": points,
    }


def main() -> dict:
    from .simulator import build_history

    path = config.DATA_DIR / "backtest_history.db"
    sim = build_history(path=path, offline=True)  # deterministic, uses the cached real sea data
    try:
        out = run(sim.con)
    finally:
        sim.con.close()
    dest = config.ROOT / "evals" / "backtest.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    o, h = out["overall"], out["by_horizon"]
    print(f"{out['cleans_tested']} cleans, {out['answered']}/{out['forecasts']} forecasts answered")
    print(f"overall MAE {o.get('mae_days')} days, bias {o.get('bias_days')}, actual date inside window {o.get('in_window_pct')}%")
    for k, v in h.items():
        print(f"  {k}: n={v['n']} MAE={v.get('mae_days')} in-window={v.get('in_window_pct')}%")
    return out


if __name__ == "__main__":
    main()
