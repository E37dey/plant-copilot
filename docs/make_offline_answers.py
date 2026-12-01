"""Record answers for the offline demo mode (no internet, or Claude unavailable).

  PYTHONPATH=src python docs/make_offline_answers.py   ->  web/offline_answers.json

Each answer is a real run of the assistant, stored with the date it was recorded. The dashboard
shows them only when the live assistant cannot be reached, and labels them as prerecorded.
A few cents in total.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from plant_copilot import agent, docs_rag

QUESTIONS = [
    "מה מצב המתקן עכשיו?",
    "מתי קו B יצטרך ניקוי, ולמה?",
    "יש חריגות פתוחות? מה הכי דחוף?",
    "למה האנרגיה בקו A עלתה?",
    "מה הנוהל כשהעכירות ביניקה עולה?",
    "פתח הזמנת עבודה לבדיקת משאבה A",
]
DOC_QUESTIONS = [  # the chips on the engineering screen, so every one has a recorded answer
    "מהן דרישות הבדיקה של משאבה P-101?",
    "באיזה מסמך מופיע לחץ העבודה המרבי?",
    "מה מגבלת הרעידות של המשאבה?",
    "מה מומנט ההידוק של ברגי הגוף?",
    "What is the maximum feed pressure of the membrane?",
    "מה עלות החשמל השנתית של המשאבה?",
]
OUT = Path(__file__).resolve().parent.parent / "web" / "offline_answers.json"


def main() -> None:
    bank = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {}
    bank.setdefault("assistant", {})
    bank["_note"] = "תשובות שהוקלטו מהרצה אמיתית של העוזר על המתקן המדומה. מוצגות רק כשהעוזר לא זמין, עם תווית."
    for q in ([] if "--docs-only" in sys.argv else QUESTIONS):
        r = agent.ask(q, role="operator", user="offline-recorder")
        bank["assistant"][q] = {"answer": r["answer"], "tools": [s["tool"] for s in r.get("trace", [])],
                                "model": r.get("model"), "recorded": time.strftime("%d.%m.%Y")}
        print("ok", q, r.get("model"), r.get("cost_usd"))
    bank.setdefault("docs", {})
    for q in DOC_QUESTIONS:  # the documents copilot: same answer, citations and "not found" as live
        r = docs_rag.answer(q, role="engineer", user="offline-recorder")
        bank["docs"][q] = {k: r.get(k) for k in ("answer", "citations", "found", "grounded", "note", "model")} | {"recorded": time.strftime("%d.%m.%Y")}
        print("ok docs", q, r.get("found"), r.get("model"))
    OUT.write_text(json.dumps(bank, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
