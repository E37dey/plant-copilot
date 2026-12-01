"""Quality checks for what the unit tests cannot judge: the agents' writing and the decision engine.

  python -m plant_copilot agent-eval   ->  evals/agent_eval.json

1. Decision engine, replayed over history: the plant is cut at noon of every 3rd day of the last
   60 days (no future data), and at each point the recommendation must never be an option that is
   past the cleaning limit, overlaps the other train's clean, or "wait for the failure".
2. Grounded writing: the shift briefing and the work-order rationale are written by Haiku N times
   on today's facts. Counted: how often the text passes the number check (every number is in the
   facts), how often it falls back to the template, line counts, cost. A few cents in total.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime, timedelta

from . import analytics as an
from . import agents, config, decisions
from .backtest import _cut
from .historian import open_ro


def replay_decisions(days: int = 60, step_days: int = 3) -> dict:
    src = open_ro()
    end = datetime.fromisoformat(an.latest_ts(src))
    points, bad = 0, []
    recs = {"pump": {}, "cip": {}}
    for k in range(days // step_days, 0, -1):
        as_of = (end - timedelta(days=k * step_days)).replace(hour=12, minute=0).isoformat(timespec="minutes")
        con = _cut(src, as_of)
        try:
            for d in decisions.all_decisions(con, [])["decisions"]:
                points += 1
                o = d["options"][d["recommend"]]
                recs[d["kind"]][o["label"]] = recs[d["kind"]].get(o["label"], 0) + 1
                why = [w for w, hit in (("past_limit", o.get("past_limit")), ("overlap", o.get("overlap")),
                                        ("waits_for_failure", o.get("if_fails_ils") is not None)) if hit]
                safe = [x for x in d["options"] if not x.get("past_limit") and not x.get("overlap")
                        and x.get("if_fails_ils") is None]
                if why and safe:  # a bad pick only counts when a safe option existed
                    bad.append({"as_of": as_of, "decision": d["id"], "option": o["label"], "why": why})
                elif why and o.get("days") != min(x["days"] for x in d["options"] if x.get("days") is not None):
                    bad.append({"as_of": as_of, "decision": d["id"], "option": o["label"],
                                "why": why + ["not_the_earliest_when_nothing_is_safe"]})
        finally:
            con.close()
    src.close()
    return {"points": points, "violations": len(bad), "violation_cases": bad[:10],
            "recommendations": recs, "pass": not bad,
            "rule": "the recommendation is never past the limit, an overlap or 'wait for failure' when a safe option "
                    "exists; when none is safe, it is the earliest one"}


def grounded_writing(n: int = 5) -> dict:
    trace = ["shift_briefer"]  # the eval reads under the briefer's own scope
    facts = agents._brief_facts(trace)
    con = open_ro()
    try:
        f = next((x for x in an.anomalies(con, days=30)["findings"] if x["severity"] == "high"), None)
    finally:
        con.close()
    out = {}
    jobs = [("shift_brief", agents._BRIEF_PROMPT, facts, 3, 4)]
    if f:
        per_day = round(((f.get("cost_estimate") or {}).get("ils_per_month") or 0) / 30)
        jobs.append(("wo_rationale", agents._WHY_PROMPT,
                     {"finding": {k: f.get(k) for k in ("title", "train", "evidence", "impact", "suggested_action", "since")},
                      "extra_energy_ils_per_day": per_day}, 1, 2))
    for name, prompt, fx, lo, hi in jobs:
        runs = [agents.grounded_text(prompt, fx, f"eval:{name}", min_lines=lo, max_lines=hi) for _ in range(n)]
        ok = [r for r in runs if r["lines"]]
        out[name] = {"runs": n, "grounded": len(ok), "grounded_pct": round(100 * len(ok) / n),
                     "fallback_notes": [r["note"] for r in runs if not r["lines"]],
                     "avg_lines": round(statistics.mean(len(r["lines"]) for r in ok), 1) if ok else None,
                     "cost_usd": round(sum(r["cost_usd"] for r in runs), 4),
                     "sample": ok[0]["lines"] if ok else None}
    return out


def main() -> dict:
    res = {"when": datetime.now().isoformat(timespec="minutes"), "decision_replay": replay_decisions(),
           "grounded_writing": grounded_writing()}
    p = config.ROOT / "evals" / "agent_eval.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    dr, gw = res["decision_replay"], res["grounded_writing"]
    print(f"decision replay: {dr['points']} decisions, {dr['violations']} violations")
    for k, v in gw.items():
        print(f"{k}: {v['grounded']}/{v['runs']} grounded, ${v['cost_usd']}")
    return res
