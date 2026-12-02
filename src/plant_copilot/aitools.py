"""Choosing an AI tool or vendor, and running a pilot to a go / change / stop decision.

- evaluate(): a weighted score of four generic option types (no product or vendor names) for one use case,
  with a hard gate: an option that fails a mandatory requirement of the use case is "not eligible" and is never
  recommended, whatever its score (the same method as procurement.score_quotes). A requirement can be met
  "subject to contract" (the option stays eligible, the condition is shown). The scores are EXAMPLE values from
  data/aitools.json on a 1..5 scale, mapped to 0..100 with (s-1)/4; a pilot replaces them with measurements.
- measured(): what this hub really measured about itself. The hub is built as option 2 (a model through an API
  with our own code and tools), so these are measurements of that option, kept apart from the example scores.
  Read through the existing code (hub.quality, guard) and the eval result files the other screens read.
- pilots(): the portfolio initiatives in POC or pilot that have a written plan (data/aitools_pilots.json), each
  with criteria fixed in advance, target against measured (only where the system computes it) and the rule for
  go / change / stop. A criterion that measures something near the hypothesis, not the hypothesis itself, is a
  proxy: it is shown, it never decides go on its own. Where the implementation plan (data/implementation.json)
  already wrote a gate, the pilot takes its target from there. Days to the gate count from today's real date,
  not from the simulated plant clock. A decision becomes a request in the approvals center (aitools_api.py),
  never an action.

Deterministic. No model calls.
"""

from __future__ import annotations

import json
import math
from datetime import date
from pathlib import Path

from . import config, guard, hub

MAX_WEIGHT = 100
MIN_WEIGHT_SUM = 1
PILOT_STAGES = ("poc", "pilot")
DECISION_HE = {"go": "להמשיך להטמעה", "change": "לשנות ולהמשיך בפיילוט", "stop": "לעצור"}
DECISION_RULES = [
    ("go", "כל הקריטריונים נמדדו ועומדים ביעד, ולפחות אחד מהם מודד את ההשערה עצמה ולא רק מדד עקיף"),
    ("change", "כל מצב אחר: קריטריון רשות או מדד עקיף לא עומד ביעד, או שקריטריון עוד לא נמדד. ממשיכים עם תיקון או עם השלמת המדידה"),
    ("stop", "קריטריון חובה נמדד ולא עומד ביעד, או שתאריך השער עבר (לפי תאריך היום, לא זמן המתקן) וקריטריון חובה עוד לא נמדד"),
]
RISK = {"go": "בינוני", "change": "נמוך", "stop": "נמוך"}
ACTION = {"go": "העברת היוזמה לשלב הבא בתיק היוזמות, על ידי מהנדס, אחרי האישור. שום מערכת לא משתנה מכאן.",
          "change": "המשך הפיילוט עם התיקון וההשלמה של המדידות שחסרות, עד השער.",
          "stop": "סגירת המסלול הזה בפיילוט ותיעוד מה שנלמד. בלי פיתוח נוסף בו."}
STATUS_HE = {"pass": "עומד ביעד", "fail": "לא עומד ביעד", "not_measured": "טרם נמדד"}
CLOCK_HE = "תאריך היום (לא זמן המתקן)"
HORIZON_HE = {"last_7_days": "בשבוע שלפני הניקוי", "7_to_14_days_ahead": "שבוע עד שבועיים לפני הניקוי",
              "more_than_14_days_ahead": "יותר מ-14 יום לפני הניקוי"}
CONTEXT_LABEL = {"backtest_in_window": "הניקוי בפועל נפל בחלון שהמערכת הציגה, כל החיזויים בשני הקווים"}
LRI, PDI = "⁦", "⁩"   # isolate "≥ 90%" as left-to-right inside Hebrew text, wherever the text is shown


def ltr(s) -> str:
    return f"{LRI}{s}{PDI}"


# ---------------------------------------------------------------- data
def spec(path: Path | None = None) -> dict:
    return json.loads(Path(path or config.ROOT / "data" / "aitools.json").read_text(encoding="utf-8"))


def pilot_plans(path: Path | None = None) -> dict:
    return json.loads(Path(path or config.ROOT / "data" / "aitools_pilots.json").read_text(encoding="utf-8"))


def _use_case(sp: dict, uc_id: str) -> dict:
    uc = next((u for u in sp["use_cases"] if u["id"] == uc_id), None)
    if not uc:
        raise KeyError(f"מקרה שימוש לא מוכר: {str(uc_id)[:40]}")
    return uc


def _attr_he(sp: dict, attr: str, val) -> str:
    key = str(val).lower() if isinstance(val, bool) else str(val)
    return sp["attributes"].get(attr, {}).get("values", {}).get(key, key)


def half_up(x: float) -> int:
    """47.5 -> 48 and 52.5 -> 53, as a person rounds (Python's round() would give 48 and 52)."""
    return int(math.floor(x + 0.5))


# ---------------------------------------------------------------- weighted score with a hard gate
def check_weights(raw, defaults: dict[str, float]) -> dict[str, float]:
    """Weights from the page. Missing criteria keep the use case's default. Each weight is a number between 0 and
    MAX_WEIGHT; they need not sum to 100, the score divides by their sum (normalised), but the sum must be at least
    MIN_WEIGHT_SUM. Anything else is refused with a reason (ValueError): unknown criterion, a string, a boolean,
    NaN, infinity, a negative or a huge number."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError("משקלים: צריך רשימה של קריטריון ומספר")
    w = dict(defaults)
    for k, v in raw.items():
        if k not in defaults:
            raise ValueError(f"קריטריון לא מוכר: {str(k)[:40]}")
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise ValueError(f"משקל {k}: צריך מספר")
        ok = (0 <= v <= MAX_WEIGHT) if isinstance(v, int) else (math.isfinite(v) and 0 <= v <= MAX_WEIGHT)
        if not ok:  # an int is compared as an int: 10**400 never becomes a float
            raise ValueError(f"משקל {k}: מספר בין 0 ל-{MAX_WEIGHT}")
        w[k] = float(v)
    if sum(w.values()) < MIN_WEIGHT_SUM:
        raise ValueError(f"סכום המשקלים קטן מ-{MIN_WEIGHT_SUM}: אין לפי מה לדרג")
    return w


def score(scores: dict[str, int], weights: dict[str, float], scale_max: int = 5) -> float:
    """0 to 100: each 1..scale_max score is mapped with (s-1)/(scale_max-1), so 1 everywhere gives 0 and scale_max
    everywhere gives 100, then the weighted mean divides by the sum of the weights."""
    tot = sum(weights.values())
    return 100 * sum(weights[k] * (scores[k] - 1) for k in weights) / ((scale_max - 1) * tot)


def evaluate(uc_id: str, weights: dict | None = None, path: Path | None = None) -> dict:
    sp = spec(path)
    uc = _use_case(sp, uc_id)
    crit = [c["id"] for c in sp["criteria"]]
    smax = sp.get("scale_max", 5)
    w = check_weights(weights, {k: float(uc["weights"][k]) for k in crit})
    tot = sum(w.values())
    rows = []
    for o in sp["options"]:
        checks = []
        for r in uc["requirements"]:
            val = o["attrs"][r["attr"]]
            ok = val in r["allowed"]
            checks.append({"id": r["id"], "label": r["label"], "ok": ok, "cond": ok and val in r.get("conditional", []),
                           "attr": sp["attributes"][r["attr"]]["name"], "value_he": _attr_he(sp, r["attr"], val),
                           "why": o["attr_why"][r["attr"]]})
        s = {k: o["scores"][k]["s"] for k in crit}
        exact = score(s, w, smax)
        rows.append({"id": o["id"], "name": o["name"], "short": o["short"], "what": o["what"],
                     "score": half_up(exact), "score_exact": round(exact, 2),
                     "parts": {k: round(100 * w[k] * (s[k] - 1) / ((smax - 1) * tot), 1) for k in crit},
                     "scores": {k: {"s": s[k], "why": o["scores"][k]["why"]} for k in crit},
                     "checks": checks, "eligible": all(c["ok"] for c in checks),
                     "failed": [c["label"] for c in checks if not c["ok"]],
                     "conditions": [c["label"] for c in checks if c["cond"]]})
    eligible = sorted([r for r in rows if r["eligible"]], key=lambda r: -r["score_exact"])  # stable: data order on ties
    best = eligible[0] if eligible else None
    rec = None
    if best:
        why = [f"הציון המשוקלל הגבוה ביותר מבין האפשרויות שעומדות בכל דרישות החובה ({best['score']})"]
        if best["conditions"]:
            why.append("כשירה בתנאי שהחוזה מבטיח: " + ", ".join(best["conditions"]))
        if len(eligible) > 1:
            why.append(f"אחריה: {eligible[1]['short']} ({eligible[1]['score']})")
        for r in rows:
            if not r["eligible"] and r["score_exact"] > best["score_exact"]:
                why.append(f"{r['short']} קיבלה {r['score']}, אבל לא עומדת בדרישת חובה ({r['failed'][0]}), ולכן לא מומלצת")
        rec = {"id": best["id"], "name": best["name"], "short": best["short"], "score": best["score"], "why": why}
    return {"use_case": {k: uc[k] for k in ("id", "name", "short", "what")}, "requirements": uc["requirements"],
            "requirements_note": sp.get("requirements_note", ""),
            "criteria": sp["criteria"], "weights": w, "default_weights": {k: float(uc["weights"][k]) for k in crit},
            "weights_sum": tot, "weights_pct": {k: round(100 * w[k] / tot, 1) for k in crit}, "normalised": tot != 100,
            "rows": rows, "eligible_count": len(eligible), "recommendation": rec, "scale_max": smax,
            "rules": ["דרישת חובה שלא מתקיימת פוסלת את האפשרות, בלי קשר לציון. 'תלוי בחוזה' כשיר רק אם החוזה מבטיח את זה",
                      f"ציון = 100 × סכום של משקל × (ציון − 1), חלקי {smax - 1} × סכום המשקלים. ציון 1 בכל קריטריון נותן 0, ציון {smax} בכל קריטריון נותן 100",
                      f"משקלים שלא מסתכמים ל-100 מנורמלים לסכום שלהם. משקל שלילי, לא מספר או מעל {MAX_WEIGHT} נדחה, וגם סכום קטן מ-{MIN_WEIGHT_SUM}",
                      "הציונים לדוגמה. בפיילוט מחליפים אותם במדידה, כמו בכרטיס 'נמדד במערכת הזו'"],
            "note": "ציון לדוגמה, נקבע בפיילוט. אין כאן שם של מוצר או ספק: אלה סוגי אפשרויות."}


# ---------------------------------------------------------------- what this hub measured
def _evals(name: str) -> dict:
    try:
        return json.loads((config.ROOT / "evals" / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def measured() -> dict:
    """The hub's own numbers: the latest eval runs (evals/*.json, through hub.quality where it has them) and the
    model-call log of this server (guard). A value that does not exist is None, and `missing` says why."""
    q = hub.quality()
    res = _evals("results")
    ag = _evals("agent_eval")
    missing = []
    ev = None
    if q.get("worst_pass_pct") is not None:
        bm = (res.get("routing") or {}).get("by_model") or {}
        ev = {"worst_pass_pct": q["worst_pass_pct"], "scenarios": q.get("scenarios"), "repeat": res.get("repeat"),
              "decision": q.get("decision"), "ran_at": q.get("ran_at"), "grounding_pct": q.get("grounding_pct"),
              "numbers_checked": (res.get("grounding") or {}).get("numbers_checked"), "p95_s": q.get("p95_s"),
              "avg_cost_usd": q.get("avg_cost_usd"),
              "by_model": [{"model": m, "questions": v["questions"], "passed": v["passed"],
                            "pass_pct": round(100 * v["passed"] / v["questions"]) if v.get("questions") else None,
                            "avg_cost_usd": v.get("avg_cost_usd")} for m, v in bm.items()],
              "source": "evals/results.json"}
    else:
        missing.append("אין תוצאת eval של העוזר (evals/results.json חסר או פגום)")
    agents = None
    gw = ag.get("grounded_writing") or {}
    if gw and q.get("agents_grounded_pct") is not None:
        agents = {"grounded_pct": q["agents_grounded_pct"], "texts": sum(v.get("runs", 0) for v in gw.values()),
                  "decision_points": q.get("decision_points"), "decision_violations": q.get("decision_violations"),
                  "when": ag.get("when"), "source": "evals/agent_eval.json"}
    else:
        missing.append("אין תוצאת eval של הסוכנים (evals/agent_eval.json)")
    calls: dict = {}
    for r in guard.asks():
        m = calls.setdefault(r.get("model") or "?", {"calls": 0, "usd": 0.0})
        m["calls"] += 1
        m["usd"] += r.get("cost_usd") or 0
    ops = guard.ops_metrics()
    live = {"calls": sum(v["calls"] for v in calls.values()),
            "by_model": [{"model": k, "calls": v["calls"], "usd": round(v["usd"], 4)} for k, v in sorted(calls.items(), key=lambda kv: -kv[1]["usd"])],
            "spent_today_usd": guard.spent_today(), "daily_budget_usd": config.DAILY_BUDGET_USD,
            "p95_seconds": ops.get("p95_seconds"), "error_rate_pct": ops.get("error_rate_pct"),
            "avg_cost_usd": ops.get("avg_cost_usd"), "killed": guard.killed()}
    if not live["calls"]:
        missing.append("אין קריאות למודל ביומן של השרת הזה, ולכן אין עלות, זמן תגובה ושיעור שגיאות בפועל להציג")
    return {"eval": ev, "agents": agents, "live": live, "missing": missing,
            "option": "api_own_code",
            "note": "ה-Hub הזה בנוי כאפשרות 'API עם קוד שלנו'. אלה מדידות שלו, על המתקן המדומה, לא ציון לדוגמה. את האפשרויות האחרות מודדים רק בפיילוט."}


# ---------------------------------------------------------------- pilots
def _fmt(v: float, unit: str) -> str:
    if unit == "$":
        return "$" + (f"{v:.5f}".rstrip("0").rstrip(".") if 0 < abs(v) < 0.01 else f"{v:.2f}")
    s = f"{v:,.2f}".rstrip("0").rstrip(".") if isinstance(v, float) else f"{v:,}"
    return s + ("%" if unit == "%" else "")


def _target_shown(c: dict) -> str:
    if c["op"] == "<=" and c["target"] == 0:
        return "0"
    return ("≥ " if c["op"] == ">=" else "≤ ") + _fmt(c["target"], c.get("unit", ""))


def backtest_runs() -> tuple[dict, dict, str] | None:
    """The CIP-forecast backtest the rest of the hub quotes: the many-cycles run (5 years of simulated plant), and
    only when it is missing the single short run. Returns (that run, the whole file, a label)."""
    bt = _evals("backtest")
    mc = bt.get("many_cycles") or {}
    if mc.get("overall") and mc.get("by_train_horizon"):
        seeds = len(mc.get("seeds") or [])
        return mc, bt, f"{mc['cleans_tested']:,} ניקויים, {mc.get('answered', mc.get('forecasts')):,} חיזויים, {seeds} הרצות של שנה"
    if bt.get("overall") and bt.get("by_train_horizon"):
        return bt, bt, f"{bt.get('cleans_tested')} ניקויים, {bt.get('forecasts'):,} חיזויים, הרצה קצרה אחת"
    return None


def _bt_source(bt: dict, label: str) -> str:
    return f"בדיקה לאחור על המתקן המדומה: {label}, {_d(bt.get('ran_at'))}".rstrip(", ")


def metric(key: str) -> dict | None:
    """One measured value, read through the code that produced it. None when this system does not compute it.
    n_shown is the sample the value stands on, shown next to it."""
    if key.startswith(("agent_grounded:", "agent_cost_per_run:")):
        kind, name = key.split(":", 1)
        ag = _evals("agent_eval")
        g = (ag.get("grounded_writing") or {}).get(name)
        if not g or not g.get("runs"):
            return None
        src = f"eval של הסוכנים על המתקן המדומה, {_d(ag.get('when'))}"
        if kind == "agent_grounded":
            return {"value": g["grounded_pct"], "n_shown": f"{g['grounded']}/{g['runs']} טקסטים",
                    "detail": f"{g['grounded']} מתוך {g['runs']} טקסטים עברו את בדיקת המספרים", "source": src}
        if g.get("cost_usd") is None:
            return None
        return {"value": g["cost_usd"] / g["runs"], "n_shown": f"{g['runs']} טקסטים",
                "detail": f"${g['cost_usd']} ל-{g['runs']} טקסטים", "source": src}
    if key == "eval_go_runs":
        res = _evals("results")
        runs = res.get("runs") or []
        if not runs:
            return None
        go = sum(r.get("decision") == "GO" for r in runs)
        worst = min(r.get("pass_rate", 0) for r in runs)
        return {"value": go, "n_shown": f"{go}/{len(runs)} ריצות",
                "detail": f"{len(res.get('results') or [])} תרחישים בכל ריצה, הריצה החלשה {half_up(100 * worst)}%",
                "source": f"eval של העוזר, {_d(res.get('ran_at'))}"}
    if key == "backtest_in_window":
        b = backtest_runs()
        if not b:
            return None
        run, bt, label = b
        return {"value": run["overall"]["in_window_pct"], "n_shown": label.rsplit(",", 1)[0],
                "detail": f"שני הקווים, כל טווחי החיזוי. טעות ממוצעת {run['overall']['mae_days']} ימים, חציון {run['overall']['median_abs_error_days']}",
                "source": _bt_source(bt, label)}
    if key.startswith("backtest_mae:"):
        _, train, horizon = (key.split(":") + ["", ""])[:3]
        b = backtest_runs()
        if not b:
            return None
        run, bt, label = b
        by = (run.get("by_train_horizon") or {}).get(train) or {}
        h = by.get(horizon)
        if not h or not h.get("n"):
            return None
        others = "; ".join(f"{HORIZON_HE[k]}: ממוצע {v['mae_days']}, חציון {v['median_abs_error_days']} ימים ({v['n']:,} חיזויים)"
                           for k, v in by.items() if k != horizon and k in HORIZON_HE and v.get("n"))
        return {"value": h["mae_days"], "n_shown": f"{h['n']:,} חיזויים",
                "detail": f"קו {train}, {HORIZON_HE.get(horizon, horizon)}: ממוצע {h['mae_days']}, חציון {h['median_abs_error_days']} ימים. "
                          f"לשם השוואה, {others}",
                "source": _bt_source(bt, label)}
    if key == "decision_violations":
        q = hub.quality()
        if q.get("decision_violations") is None:
            return None
        return {"value": q["decision_violations"], "n_shown": f"{q['decision_violations']} מתוך {q.get('decision_points')} נקודות החלטה",
                "detail": f"הרצה חוזרת של {q.get('decision_points')} נקודות החלטה של הסוכנים, ניקוי ומשאבה",
                "source": "eval של הסוכנים על המתקן המדומה"}
    if key in ("blind_detection", "blind_false_alarms"):
        bl = _evals("blind_test")
        if not bl.get("runs"):
            return None
        types = ", ".join(sorted((bl.get("by_type") or {}).keys()))
        src = f"מבחן עיוור על המתקן המדומה, {bl['runs']} ריצות של {bl.get('days_per_run', '?')} יום, {_d(bl.get('ran_at'))}"
        if key == "blind_detection":
            return {"value": bl["detection_rate_pct"], "n_shown": f"{bl['detected']}/{bl['runs']} ריצות",
                    "detail": f"סוגי התקלות: {types}", "source": src}
        return {"value": bl["false_alarms_per_30_days"], "n_shown": f"{bl.get('false_alarms')} התרעות ב-{bl['runs']} ריצות",
                "detail": f"{bl.get('false_alarms')} התרעות שווא בכל הריצות, מחושב ל-30 יום", "source": src}
    if key == "confidential_visible_to_viewer":
        try:
            from . import docs_rag

            conf = [d["id"] for d in docs_rag.catalog("engineer") if d.get("level") == "confidential"]
            seen = [d["id"] for d in docs_rag.catalog("viewer") if d.get("level") == "confidential"]
        except Exception:  # no PDF library or no documents: nothing was measured
            return None
        if not conf:
            return None  # with no confidential document there is nothing to leak, so nothing is shown as measured
        return {"value": len(seen), "n_shown": f"{len(seen)} מתוך {len(conf)} מסמכים חסויים",
                "detail": f"{len(seen)} מתוך {len(conf)} חסויים בקטלוג", "source": "הקטלוג שהקוד מחזיר לצופה, עכשיו"}
    return None


def criterion(c: dict) -> dict:
    m = metric(c["metric"]) if c.get("metric") else None
    proxy = bool(c.get("proxy"))
    out = {k: c.get(k) for k in ("id", "label", "op", "target", "unit")} | {
        "must": bool(c.get("must")) and not proxy, "proxy": proxy, "proxy_why": c.get("proxy_why", ""),
        "unit_he": c.get("unit_he", ""), "target_shown": _target_shown(c)}
    if m is None:
        return out | {"status": "not_measured", "status_he": STATUS_HE["not_measured"], "value": None,
                      "needed": c.get("needed") or "המערכת לא מחשבת את המדד הזה"}
    v = m["value"]
    ok = v >= c["target"] if c["op"] == ">=" else v <= c["target"]
    st = "pass" if ok else "fail"
    return out | {"status": st, "status_he": STATUS_HE[st] + (", מדד עקיף" if proxy else ""), "value": v,
                  "value_shown": _fmt(v, c.get("unit", "")), "n_shown": m.get("n_shown", ""),
                  "detail": m["detail"], "source": m["source"]}


def _line(c: dict) -> str:
    u = f" {c['unit_he']}" if c.get("unit_he") else ""
    n = f" ({c['n_shown']})" if c.get("n_shown") else ""
    return f"{c['label']}: {ltr(c['value_shown'])}{u}{n}, היעד {ltr(c['target_shown'])}{u}"


def decide(criteria: list[dict], gate: date, today: date) -> tuple[str, list[str]]:
    """The written rule (DECISION_RULES), applied to the criteria as they stand. A proxy never stops a pilot and
    never makes it go on its own. `today` is the real date: the gate is a calendar date, not plant time."""
    must_fail = [c for c in criteria if c["must"] and not c.get("proxy") and c["status"] == "fail"]
    if must_fail:
        return "stop", [f"קריטריון חובה לא עומד ביעד: {_line(c)}" for c in must_fail]
    must_open = [c for c in criteria if c["must"] and not c.get("proxy") and c["status"] == "not_measured"]
    if today > gate and must_open:
        return "stop", [f"תאריך השער {dmy(gate.isoformat())} עבר לפי {CLOCK_HE}, וקריטריון חובה לא נמדד: {c['label']}"
                        for c in must_open]
    if all(c["status"] == "pass" for c in criteria) and any(not c.get("proxy") for c in criteria):
        return "go", ["כל הקריטריונים נמדדו ועומדים ביעד"]
    return "change", ([f"{'מדד עקיף ' if c.get('proxy') else ''}לא עומד ביעד: {_line(c)}" for c in criteria if c["status"] == "fail"]
                      + [f"טרם נמדד: {c['label']}" for c in criteria if c["status"] == "not_measured"]
                      + (["עומד ביעד רק במדד עקיף, שלא מודד את ההשערה עצמה"]
                         if criteria and all(c["status"] == "pass" for c in criteria) else []))


def _initiatives() -> dict:
    """The portfolio as it stands now: the written items, the submitted ideas, and any stage an engineer moved."""
    moves = hub._stage_moves()
    return {x["id"]: x | {"stage": moves.get(x["id"], {}).get("stage", x["stage"])} for x in hub._portfolio_raw()["items"] + hub.ideas()}


def dmy(iso: str) -> str:
    return f"{iso[8:10]}.{iso[5:7]}.{iso[:4]}"


def _d(iso) -> str:
    """dd.mm.yyyy from an ISO date or timestamp; empty when there is none."""
    s = str(iso or "")
    return dmy(s[:10]) if len(s) >= 10 and s[4] == "-" else ""


def gate_basis(stage: str | None) -> dict | None:
    """The gate the implementation plan already wrote for this stage (data/implementation.json, rollout)."""
    if not stage:
        return None
    try:
        plan = json.loads(config.IMPLEMENTATION_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    st = next((r for r in plan.get("rollout", []) if r.get("stage") == stage), None)
    return {"stage": st["stage"], "gate": st["gate"], "evidence": st.get("evidence", "")} if st else None


def _context(keys: list[str]) -> list[dict]:
    out = []
    for k in keys or []:
        m = metric(k)
        if m:
            unit = "%" if k == "backtest_in_window" else ""
            out.append({"id": k, "label": CONTEXT_LABEL.get(k, k), "value": m["value"], "value_shown": _fmt(m["value"], unit),
                        "n_shown": m.get("n_shown", ""), "detail": m["detail"], "source": m["source"]})
    return out


def pilots(today: date | None = None, path: Path | None = None, spec_path: Path | None = None) -> dict:
    today = today or date.today()
    plans = pilot_plans(path)
    inits = _initiatives()
    out, moved, seen_moved = [], [], set()
    rec_cache: dict = {}
    for p in plans["pilots"]:
        it = inits.get(p["initiative"])
        if not it:
            continue
        if it["stage"] not in PILOT_STAGES:
            if it["id"] not in seen_moved:
                seen_moved.add(it["id"])
                moved.append({"id": it["id"], "name": it["name"], "stage_he": hub.STAGE_HE.get(it["stage"], it["stage"])})
            continue
        crits = [criterion(c) for c in p["criteria"]]
        gate = date.fromisoformat(p["gate"])
        dec, reasons = decide(crits, gate, today)
        tool = p.get("tool") or {}
        if tool.get("use_case"):
            uc = tool["use_case"]
            if uc not in rec_cache:
                rec_cache[uc] = evaluate(uc, path=spec_path)
            ev = rec_cache[uc]
            r = ev["recommendation"]
            tool_out = {"use_case": uc, "use_case_he": ev["use_case"]["short"], "option": r["short"] if r else None,
                        "score": r["score"] if r else None,
                        "text": (f"לפי שיטת הבחירה ({ev['use_case']['short']}): {r['short']}, ציון לדוגמה {r['score']}" if r
                                 else f"לפי שיטת הבחירה ({ev['use_case']['short']}): אין אפשרות שעומדת בדרישות החובה")}
        else:
            tool_out = {"use_case": None, "text": tool.get("none", "")}
        out.append({"id": p.get("id", p["initiative"]), "initiative": it["id"], "track": p.get("track", ""),
                    "name": it["name"] + (f": {p['track']}" if p.get("track") else ""), "owner": it["owner"], "dept": it["dept"],
                    "stage": it["stage"], "stage_he": hub.STAGE_HE[it["stage"]], "hypothesis": p["hypothesis"],
                    "start": p["start"], "gate": p["gate"], "start_he": dmy(p["start"]), "gate_he": dmy(p["gate"]),
                    "days_to_gate": (gate - today).days, "criteria": crits, "tool": tool_out, "note": p.get("note"),
                    "gate_basis": gate_basis(p.get("gate_from")), "gate_note": p.get("gate_note", ""),
                    "context": _context(p.get("context")),
                    "decision": dec, "decision_he": DECISION_HE[dec], "reasons": reasons,
                    "measured": sum(c["status"] != "not_measured" for c in crits), "total": len(crits)})
    planned = {p["initiative"] for p in plans["pilots"]}
    unplanned = [{"id": x["id"], "name": x["name"], "stage_he": hub.STAGE_HE[x["stage"]]} for x in inits.values()
                 if x["stage"] in PILOT_STAGES and x["id"] not in planned]
    return {"pilots": out, "rules": [{"decision": d, "decision_he": DECISION_HE[d], "rule": t} for d, t in DECISION_RULES],
            "unplanned": unplanned, "moved_out": moved, "note": plans["_note"],
            "today": today.isoformat(), "today_he": dmy(today.isoformat()), "clock_he": CLOCK_HE}


def proposal(pid: str, today: date | None = None) -> dict:
    """The decision the rule gives now, as a request for the approvals center. Recomputed here, never taken
    from the page. KeyError: no such pilot (or its initiative left POC and pilot)."""
    today = today or date.today()
    pl = next((x for x in pilots(today)["pilots"] if x["id"] == pid), None)
    if not pl:
        raise KeyError(pid)
    ev = []
    for c in pl["criteria"]:
        u = f" {c['unit_he']}" if c.get("unit_he") else ""
        tag = "מדד עקיף" if c["proxy"] else "חובה" if c["must"] else "רשות"
        if c["status"] == "not_measured":
            ev.append(f"טרם נמדד ({tag}): {c['label']}, היעד {ltr(c['target_shown'])}{u}. חסר: {c['needed']}")
        else:
            ev.append(f"{STATUS_HE[c['status']]} ({tag}): {_line(c)}. {c['detail']}. מקור: {c['source']}")
    for x in pl["context"]:
        ev.append(f"הקשר, בלי יעד: {x['label']}: {ltr(x['value_shown'])} ({x['n_shown']}). מקור: {x['source']}")
    if pl["gate_basis"]:
        ev.append(f"השער הכתוב בתוכנית ההטמעה ({pl['gate_basis']['stage']}): {pl['gate_basis']['gate']}"
                  + (f". {pl['gate_note']}" if pl["gate_note"] else ""))
    ev.append(f"כלי: {pl['tool']['text']}")
    if pl.get("note"):
        ev.append(pl["note"])
    return {"pilot": pid, "decision": pl["decision"], "decision_he": pl["decision_he"], "gate": pl["gate"],
            "ref": f"pilot:{pid}:{pl['decision']}:{pl['gate']}",
            "title": f"החלטת פיילוט: {pl['name']}: {pl['decision_he']}",
            "request": (f"השערה: {pl['hypothesis']}. שער ההחלטה {pl['gate_he']}. לפי הכלל הכתוב, נכון ל{CLOCK_HE} "
                        f"{dmy(today.isoformat())}: {pl['decision_he']}. " + " ".join(r + "." for r in pl["reasons"]))[:2000],
            "evidence": ev, "risk": RISK[pl["decision"]], "affected": [pl["name"], pl["owner"], pl["stage_he"]],
            "action": ACTION[pl["decision"]], "reasons": pl["reasons"], "name": pl["name"]}


def overview(uc_id: str = "classified_docs", today: date | None = None) -> dict:
    sp = spec()
    return {"use_cases": [{k: u[k] for k in ("id", "name", "short", "what")} for u in sp["use_cases"]],
            "evaluation": evaluate(uc_id), "measured": measured(), "pilots": pilots(today),
            "checklist": sp["checklist"], "note": sp["_note"]}
