"""Procurement and legal checks: deterministic rules, every finding cites its source.

- compare_quotes: checks each supplier quote against the RFQ spec and budget,
  computes total cost of ownership items, and ranks only the compliant quotes.
- review_contract: checks each clause against the company playbook and cites
  the clause number. It flags; a lawyer decides.
- legal_view / contract_matrix: the same check for every contract on file, the
  policy's own proposed wording for each deviation, and one rule-by-contract table.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

from . import config


def _data(path: Path | None = None) -> dict:
    return json.loads(Path(path or config.PROCUREMENT_PATH).read_text(encoding="utf-8"))


def list_documents(path: Path | None = None) -> dict:
    d = _data(path)
    return {"rfqs": [{"id": r["id"], "title": r["title"]} for r in d["rfqs"]],
            "contracts": [{"id": c["id"], "title": c["title"], "counterparty": c["counterparty"]} for c in d["contracts"]]}


def compare_quotes(rfq_id: str, path: Path | None = None) -> dict:
    d = _data(path)
    rfq = next((r for r in d["rfqs"] if r["id"] == rfq_id), None)
    if not rfq:
        raise ValueError(f"unknown RFQ {rfq_id!r}. Known: {[r['id'] for r in d['rfqs']]}")
    s = rfq["spec"]
    rows = []
    for q in rfq["quotes"]:
        gaps = []
        if q["quantity"] < s["quantity"]:
            gaps.append(f"כמות {q['quantity']} מתוך {s['quantity']}")
        if q["element_size"] != s["element_size"]:
            gaps.append(f"גודל {q['element_size']} במקום {s['element_size']}")
        if q["salt_rejection_pct"] < s["min_salt_rejection_pct"]:
            gaps.append(f"דחיית מלחים {q['salt_rejection_pct']}% מתחת לדרישה {s['min_salt_rejection_pct']}%")
        if q.get("boron_rejection_pct", 100) < s.get("min_boron_rejection_pct", 0):
            gaps.append(f"דחיית בורון {q['boron_rejection_pct']}% מתחת לדרישה {s['min_boron_rejection_pct']}%")
        if q.get("permeate_gpd", 10**9) < s.get("min_permeate_gpd", 0):
            gaps.append(f"ספיקת תוצר {q['permeate_gpd']} gpd מתחת ל-{s['min_permeate_gpd']}")
        if q.get("max_pressure_bar", 10**9) < s.get("min_max_pressure_bar", 0):
            gaps.append(f"לחץ עבודה מרבי {q['max_pressure_bar']} בר, נדרש לפחות {s['min_max_pressure_bar']}")
        if q.get("test_conditions_match") is False:
            gaps.append("נתוני הביצוע נמדדו בתנאי בדיקה אחרים מהמפרט, ולכן אי אפשר להשוות")
        if q["active_area_ft2"] < s["min_active_area_ft2"]:
            gaps.append(f"שטח פעיל {q['active_area_ft2']} מתחת ל-{s['min_active_area_ft2']}")
        if q["delivery_days"] > s["max_delivery_days"]:
            gaps.append(f"אספקה {q['delivery_days']} ימים, מעל {s['max_delivery_days']}")
        if q["warranty_years"] < s["min_warranty_years"]:
            gaps.append(f"אחריות {q['warranty_years']} שנים, פחות מ-{s['min_warranty_years']}")
        total = q["unit_price_ils"] * q["quantity"]
        rows.append({
            "supplier": q["supplier"], "total_ils": total, "unit_price_ils": q["unit_price_ils"],
            "delivery_days": q["delivery_days"], "warranty_years": q["warranty_years"],
            "payment_terms_days": q["payment_terms_days"], "notes": q["notes"],
            "compliant": not gaps, "gaps": gaps,
            "within_budget": total <= rfq["budget_ils"],
            "cost_per_warranty_year_ils": round(total / q["warranty_years"]),
        })
    ok = sorted([r for r in rows if r["compliant"]], key=lambda r: r["cost_per_warranty_year_ils"])
    return {
        "rfq": rfq["id"], "title": rfq["title"], "budget_ils": rfq["budget_ils"], "spec": s,
        "quotes": rows,
        "ranking_rule": "רק הצעות שעומדות במפרט מדורגות, לפי עלות לשנת אחריות",
        "ranked_compliant": [r["supplier"] for r in ok],
        "note": "המלצה בלבד. ההחלטה ואישור ההזמנה אצל מנהל הרכש.",
    }


DEFAULT_CONTRACT = "CTR-OM-2026-07"
NOT_COVERED = "סעיף שאינו מכוסה במדיניות. דורש קריאה של היועץ המשפטי."
NO_VALUE = "לא הוזן ערך לסעיף, ולכן הכלל לא נבדק. דורש קריאה של היועץ המשפטי."
NOT_A_NUMBER = "הערך שהוזן לסעיף אינו מספר תקין, ולכן הכלל לא נבדק. דורש קריאה של היועץ המשפטי."
NOT_A_CODE = "הערך שהוזן לסעיף אינו קוד מוכר לכלל, ולכן הכלל לא נבדק. דורש קריאה של היועץ המשפטי."
NO_LIMIT = "הכלל במדיניות לא מגדיר סף לבדיקה. דורש קריאה של היועץ המשפטי."


def _fmt(v) -> str:
    return str(int(v)) if isinstance(v, float) and v.is_integer() else str(v)


def _number(v) -> bool:
    """A value a number rule can be checked against: a real, finite, non-negative number."""
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def _label(rule: dict, v) -> str:
    return str(rule.get("labels", {}).get(v, v))


def _unit(rule: dict) -> str:
    return f" {rule['unit']}" if rule.get("unit") else ""


def _check(rule: dict, v) -> tuple[str, str | None]:
    """One clause value against one written rule -> (status, issue). Rule kinds: max, min (numbers),
    forbidden (codes that may not appear), allowed (the only codes that may appear). Anything the code
    cannot decide (no value, a bad number, an unknown code, a rule with no limit) goes to counsel, never to "ok"."""
    if v is None:
        return "review", NO_VALUE
    if "max" in rule or "min" in rule:
        if not _number(v):
            return "review", NOT_A_NUMBER
        if "max" in rule and v > rule["max"]:
            return "flag", f"{_fmt(v)}{_unit(rule)}, המדיניות: עד {_fmt(rule['max'])}"
        if "min" in rule and v < rule["min"]:
            return "flag", f"{_fmt(v)}{_unit(rule)}, המדיניות: לפחות {_fmt(rule['min'])}"
        return "ok", None
    if "forbidden" in rule or "allowed" in rule:
        if not isinstance(v, str) or not v:
            return "review", NOT_A_CODE
        if v in rule.get("forbidden", []):
            return "flag", (f"{_label(rule, v)}: אסור לפי המדיניות" if v in rule.get("labels", {}) else "סעיף אסור לפי המדיניות")
        if "allowed" in rule and v not in rule["allowed"]:
            return "flag", f"{_label(rule, v)}, המדיניות: {rule.get('policy_he') or ' או '.join(_label(rule, a) for a in rule['allowed'])}"
        return "ok", None
    return "review", NO_LIMIT


def _why(rule: dict, kind: str | None) -> str | None:
    """The reason for a rule, in the words that fit this kind of contract."""
    return rule.get("why_by_kind", {}).get(kind) or rule.get("why")


def applies(rule: dict, kind: str | None) -> bool:
    """Does the policy expect a clause on this topic in this kind of contract? No applies_to = every kind."""
    return "applies_to" not in rule or kind in rule["applies_to"]


def review_contract(contract_id: str, path: Path | None = None) -> dict:
    d = _data(path)
    c = next((x for x in d["contracts"] if x["id"] == contract_id), None)
    if not c:
        raise ValueError(f"unknown contract {contract_id!r}. Known: {[x['id'] for x in d['contracts']]}")
    pb = d["playbook"]
    findings = []
    for cl in c["clauses"]:
        rule = pb.get(cl["topic"])
        if not rule:  # not covered by the playbook: shown for a person to read, never silently dropped
            findings.append({"clause": cl["id"], "topic": cl["topic"], "text": cl["text"], "status": "review",
                             "issue": NOT_COVERED, "why": None})
            continue
        status, issue = _check(rule, cl.get("value"))
        findings.append({"clause": cl["id"], "topic": cl["topic"], "text": cl["text"],
                         "status": status, "issue": issue, "why": _why(rule, c.get("kind")) if status == "flag" else None})
    flags = [f for f in findings if f["status"] == "flag"]
    return {"contract": c["id"], "title": c["title"], "counterparty": c["counterparty"],
            "flags": len(flags), "needs_review": [f["clause"] for f in findings if f["status"] == "review"],
            "findings": findings,
            "note": "סימון בלבד לפי מדיניות החברה. ההחלטה אצל היועץ המשפטי."}


def missing_topics(contract_id: str, path: Path | None = None) -> list[dict]:
    """Topics the policy expects in this kind of contract that have no clause in it. For counsel to decide:
    the absence is a fact, whether the contract needs the clause is not decided by code."""
    d = _data(path)
    c = next((x for x in d["contracts"] if x["id"] == contract_id), None)
    if not c:
        raise ValueError(f"unknown contract {contract_id!r}. Known: {[x['id'] for x in d['contracts']]}")
    have = {cl["topic"] for cl in c["clauses"]}
    return [{"topic": k, "topic_he": v.get("topic_he", k), "rule": rule_text(v), "why": _why(v, c.get("kind"))}
            for k, v in d["playbook"].items() if k not in have and applies(v, c.get("kind"))]


def rule_text(rule: dict) -> str:
    """The rule as one short line, the way the policy table shows it, built from the rule itself."""
    if rule.get("rule_he"):
        return rule["rule_he"]
    if "forbidden" in rule:
        return "אסור: " + " או ".join(_label(rule, x) for x in rule["forbidden"])
    if "allowed" in rule:
        return "חובה: " + " או ".join(_label(rule, x) for x in rule["allowed"])
    if "max" in rule and "min" in rule:
        return f"בין {_fmt(rule['min'])} ל-{_fmt(rule['max'])}{_unit(rule)}"
    if "max" in rule or "min" in rule:
        return f"{'עד' if 'max' in rule else 'לפחות'} {_fmt(rule.get('max', rule.get('min')))}{_unit(rule)}"
    return "אין סף מוגדר"


def value_text(rule: dict | None, v) -> str:
    """The value typed next to a clause, as the screen shows it (a number with its unit, or a code's label)."""
    if v is None:
        return "אין"
    if isinstance(v, bool) or (isinstance(v, float) and not math.isfinite(v)):
        return "לא ערך תקין"
    if rule and ("max" in rule or "min" in rule):
        return f"{_fmt(v)}{_unit(rule)}" if _number(v) else "לא מספר תקין"
    return _label(rule or {}, v)


def proposed_wording(rule: dict) -> str | None:
    """Wording for counsel, taken from the written policy, with the policy's own limit filled in.
    [להשלמה] marks a figure the policy leaves to counsel."""
    t = rule.get("proposed")
    if not t:
        return None
    if "{limit}" in t:
        lim = rule.get("max", rule.get("min"))
        return t.replace("{limit}", _fmt(lim)) if lim is not None else None
    return t


def _injection(text: str | None) -> list[str]:
    from .guard import _rx  # the same pattern list the guard uses; a page view, so nothing is logged
    return sorted({m.group(0) for m in _rx.finditer(text or "")})


def contract_matrix(path: Path | None = None) -> dict:
    """Every policy rule against every contract: met, deviates, for counsel, missing (the policy expects a clause
    in this kind of contract and there is none) or not relevant to this kind. Rows with the most deviations and
    gaps come first, so a problem that recurs across contracts is on top."""
    d = _data(path)
    pb = d["playbook"]
    kinds = {c["id"]: c.get("kind") for c in d["contracts"]}
    cols = [{"id": c["id"], "short": c.get("short", c["id"]), "kind_he": c.get("kind_he", "")} for c in d["contracts"]]
    per = {c["id"]: review_contract(c["id"], path)["findings"] for c in cols}

    def cell(cid: str, fs: list[dict], rule: dict | None) -> dict:
        if fs:
            st = ("flag" if any(f["status"] == "flag" for f in fs)
                  else "review" if any(f["status"] == "review" for f in fs) else "ok")
        else:
            st = "missing" if rule is not None and applies(rule, kinds[cid]) else "na"
        return {"contract": cid, "status": st, "clauses": [f["clause"] for f in fs]}

    rows = []
    for k, v in pb.items():
        cells = [cell(c["id"], [f for f in per[c["id"]] if f["topic"] == k], v) for c in cols]
        rows.append({"topic": k, "topic_he": v.get("topic_he", k), "rule": rule_text(v), "cells": cells,
                     "flags": sum(x["status"] == "flag" for x in cells),
                     "missing": sum(x["status"] == "missing" for x in cells),
                     "with_clause": sum(x["status"] not in ("missing", "na") for x in cells)})
    rows.sort(key=lambda r: (-(r["flags"] + r["missing"]), -r["flags"], -r["with_clause"]))  # stable among equals
    other = [cell(c["id"], [f for f in per[c["id"]] if f["topic"] not in pb], None) for c in cols]
    return {"contracts": cols, "rows": rows,
            "outside_policy": {"topic_he": "סעיפים שהמדיניות לא מכסה", "cells": other},
            "recurring": [{"topic": r["topic"], "topic_he": r["topic_he"], "flags": r["flags"], "of": r["with_clause"]}
                          for r in rows if r["flags"] >= 2],
            "missing": {c["id"]: sum(r["cells"][i]["status"] == "missing" for r in rows) for i, c in enumerate(cols)},
            "note": "חריגה: הערך בסעיף לא עומד בכלל הכתוב. חסר: המדיניות מצפה לסעיף כזה בחוזה מהסוג הזה ואין בו; "
                    "היועץ מחליט אם להוסיף. לא רלוונטי: המדיניות לא מצפה לסעיף כזה בסוג החוזה הזה."}


def legal_view(contract_id: str = DEFAULT_CONTRACT, path: Path | None = None) -> dict:
    """The legal screen for one contract. The keys the screen had before (contract ... topics_he) keep their
    shape for the default contract; the picker, typed values, proposed wording, gaps and the matrix are added keys."""
    c = review_contract(contract_id, path)  # ValueError for an unknown id
    for f in c["findings"]:
        f["injection"] = _injection(f.get("text"))
    d = _data(path)
    pb, raw = d["playbook"], next(x for x in d["contracts"] if x["id"] == contract_id)
    kind = raw.get("kind")
    present = {f["topic"] for f in c["findings"]}
    rules = [{"topic": k, "topic_he": v.get("topic_he", k), "rule": rule_text(v), "why": _why(v, kind)}
             for k, v in pb.items() if k in present]
    topics_he = ({k: v.get("topic_he", k) for k, v in pb.items() if k in present}
                 | {k: n for k, n in d.get("other_topics_he", {}).items() if k in present})
    matrix = contract_matrix(path)
    contracts = []
    for x in d["contracts"]:
        r = c if x["id"] == contract_id else review_contract(x["id"], path)
        contracts.append({"id": x["id"], "title": x["title"], "short": x.get("short", x["id"]), "kind_he": x.get("kind_he", ""),
                          "counterparty": x["counterparty"], "synthetic": bool(x.get("synthetic")),
                          "clauses": len(r["findings"]), "flags": r["flags"], "review": len(r["needs_review"]),
                          "ok": sum(f["status"] == "ok" for f in r["findings"]), "missing": matrix["missing"][x["id"]],
                          "injection": sum(bool(_injection(f["text"])) for f in r["findings"])})
    by_id = {cl["id"]: cl for cl in raw["clauses"]}
    return c | {"rules": rules, "topics_he": topics_he} | {
        "kind_he": raw.get("kind_he", ""), "short": raw.get("short", raw["id"]), "synthetic": bool(raw.get("synthetic")),
        "values": {f["clause"]: value_text(pb.get(f["topic"]), by_id[f["clause"]].get("value")) for f in c["findings"]},
        "forbidden": [f["clause"] for f in c["findings"]
                      if f["status"] == "flag" and by_id[f["clause"]].get("value") in pb[f["topic"]].get("forbidden", [])],
        "proposed": {f["clause"]: proposed_wording(pb[f["topic"]]) for f in c["findings"]
                     if f["status"] == "flag" and proposed_wording(pb[f["topic"]])},
        "missing": missing_topics(contract_id, path),
        "policy_rules": len(pb), "default": DEFAULT_CONTRACT, "contracts": contracts, "matrix": matrix}


# ---------------------------------------------------------------- weighted score, TCO, risks, critical gate
CRITICAL = ("כמות", "גודל", "דחיית מלחים", "דחיית בורון", "ספיקת תוצר", "לחץ עבודה", "נמדדו בתנאי בדיקה", "שטח פעיל")
DEFAULT_WEIGHTS = {"price": 35, "tco": 20, "delivery": 20, "warranty": 15, "risk": 10}
TCO_YEARS = 5
UNCOVERED_YEAR_PCT = 4.0  # example: yearly service/replacement reserve, % of price, for years outside warranty


def score_quotes(rfq_id: str, weights: dict | None = None, path: Path | None = None) -> dict:
    """Weighted comparison with a hard gate: a quote with a critical technical gap is never recommended,
    whatever its price or score. Every value names the quote field it came from."""
    w = {**DEFAULT_WEIGHTS, **{k: float(v) for k, v in (weights or {}).items() if k in DEFAULT_WEIGHTS}}
    base = compare_quotes(rfq_id, path)
    d = _data(path)
    rfq = next(r for r in d["rfqs"] if r["id"] == rfq_id)
    raw = {q["supplier"]: q for q in rfq["quotes"]}
    rows = []
    for q in base["quotes"]:
        crit = [g for g in q["gaps"] if g.startswith(CRITICAL) or any(c in g for c in CRITICAL)]
        minor = [g for g in q["gaps"] if g not in crit]
        tco = q["total_ils"] * (1 + max(0, TCO_YEARS - q["warranty_years"]) * UNCOVERED_YEAR_PCT / 100)
        risks = []
        if q["delivery_days"] > 30:
            risks.append(f"אספקה של {q['delivery_days']} ימים")
        if q["warranty_years"] < 3:
            risks.append(f"אחריות קצרה ({q['warranty_years']} שנים)")
        if not q["within_budget"]:
            risks.append("מעל התקציב")
        if q["payment_terms_days"] < 30:
            risks.append(f"תנאי תשלום קצרים ({q['payment_terms_days']} ימים)")
        src = raw[q["supplier"]].get("source", f"{rfq_id} · הצעה של {q['supplier']}")
        rows.append({**q, "tco_ils": round(tco, -2), "critical_gaps": crit, "minor_gaps": minor, "risks": risks,
                     "risk_level": "גבוה" if crit else "בינוני" if (minor or len(risks) > 1) else "נמוך",
                     "sources": {"price": f"{src}: unit_price_ils × quantity", "delivery": f"{src}: delivery_days",
                                 "warranty": f"{src}: warranty_years", "spec": f"{src}: נתוני ביצוע מול {rfq_id}"}})

    def norm(vals, v, lower_better=True):
        lo, hi = min(vals), max(vals)
        return 1.0 if hi == lo else ((hi - v) / (hi - lo) if lower_better else (v - lo) / (hi - lo))
    tot = sum(w.values()) or 1
    for r in rows:
        parts = {"price": norm([x["total_ils"] for x in rows], r["total_ils"]),
                 "tco": norm([x["tco_ils"] for x in rows], r["tco_ils"]),
                 "delivery": norm([x["delivery_days"] for x in rows], r["delivery_days"]),
                 "warranty": norm([x["warranty_years"] for x in rows], r["warranty_years"], lower_better=False),
                 "risk": {"נמוך": 1.0, "בינוני": 0.5, "גבוה": 0.0}[r["risk_level"]]}
        r["score_parts"] = {k: round(100 * v) for k, v in parts.items()}
        r["score"] = round(100 * sum(w[k] * parts[k] for k in w) / tot)
    eligible = sorted([r for r in rows if not r["critical_gaps"]], key=lambda r: (-r["score"], r["tco_ils"]))
    best = eligible[0] if eligible else None
    top_any = max(rows, key=lambda r: r["score"])
    rec = None
    if best:
        rec = {"supplier": best["supplier"], "score": best["score"],
               "conditional": bool(best["minor_gaps"]),
               "why": [f"הציון המשוקלל הגבוה ביותר מבין ההצעות בלי פער קריטי ({best['score']})",
                       f"עלות בעלות ל-{TCO_YEARS} שנים: ₪{best['tco_ils']:,.0f}"]
                      + ([f"בתנאי: {g}" for g in best["minor_gaps"]])}
        if top_any is not best:
            rec["why"].append(f"{top_any['supplier']} קיבל ציון {top_any['score']}, אבל יש לו פער קריטי ולכן לא מומלץ")
    return {"rfq": rfq_id, "title": base["title"], "budget_ils": base["budget_ils"], "weights": w, "rows": rows,
            "recommendation": rec,
            "rules": [f"פער קריטי ({', '.join(CRITICAL)}) חוסם המלצה, בלי קשר למחיר או לציון",
                      f"עלות בעלות = מחיר + {UNCOVERED_YEAR_PCT}% מהמחיר לכל שנה מחוץ לאחריות, עד {TCO_YEARS} שנים (הנחה לדוגמה)",
                      "ציון = סכום משוקלל של ערכים מנורמלים בין ההצעות"],
            "note": "המלצה בלבד. אין הזמנה ואין פנייה לספק. ההחלטה אצל מנהל הרכש, דרך מרכז האישורים."}
