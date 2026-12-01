"""Procurement and legal checks: deterministic rules, every finding cites its source.

- compare_quotes: checks each supplier quote against the RFQ spec and budget,
  computes total cost of ownership items, and ranks only the compliant quotes.
- review_contract: checks each clause against the company playbook and cites
  the clause number. It flags; a lawyer decides.
"""

from __future__ import annotations

import json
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
                             "issue": "סעיף שאינו מכוסה במדיניות. דורש קריאה של היועץ המשפטי.", "why": None})
            continue
        v, issue = cl["value"], None
        if "max" in rule and isinstance(v, (int, float)) and v > rule["max"]:
            issue = f"{v} {rule['unit']}, המדיניות: עד {rule['max']}"
        elif "min" in rule and isinstance(v, (int, float)) and v < rule["min"]:
            issue = f"{v} {rule['unit']}, המדיניות: לפחות {rule['min']}"
        elif "forbidden" in rule and v in rule["forbidden"]:
            issue = "סעיף אסור לפי המדיניות"
        findings.append({"clause": cl["id"], "topic": cl["topic"], "text": cl["text"],
                         "status": "flag" if issue else "ok", "issue": issue, "why": rule["why"] if issue else None})
    flags = [f for f in findings if f["status"] == "flag"]
    return {"contract": c["id"], "title": c["title"], "counterparty": c["counterparty"],
            "flags": len(flags), "needs_review": [f["clause"] for f in findings if f["status"] == "review"],
            "findings": findings,
            "note": "סימון בלבד לפי מדיניות החברה. ההחלטה אצל היועץ המשפטי."}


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
