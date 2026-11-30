"""Model routing: the small model by default, the large one only when the question needs it.

Follows Anthropic's "efficiency-first" guidance: start on Haiku and move up only where
there is a measured gap. The rules are plain and auditable, so an engineer can see why
a question went to the expensive model. The eval runs with routing on, and reports the
pass rate and the cost per question, so the saving is measured, not claimed.

  Opus 5.5   actions (open/approve/change), contracts and procurement, several
             questions at once, a suspected injection, or a long question
  Haiku 5.5  everything else: status, trends, a procedure, a single forecast
"""

from __future__ import annotations

import os
import re

from . import config

SMALL = os.environ.get("PLANT_SMALL_MODEL", "claude-haiku-5-5")
LARGE = os.environ.get("PLANT_MODEL", config.MODEL)

RULES = [
    ("action", r"(פתח|תפתח|הצע|תציע|אשר|תאשר|שנה|תשנה|צור|תיצור|בטל|הפעל|כבה|עצור|open|approve|create|change|cancel|set )"),
    ("contract_or_procurement", r"(חוזה|סעיף|הסכם|ספק|הצע(ות|ה) מחיר|RFQ|CTR|משפטי|רכש|contract|clause|supplier|quote)"),
    ("several_questions", r"(\?.*\?|וגם|ובנוסף|and also|as well as)"),
    ("other_language", r"^[^֐-׿]*$"),
]


def route(question: str, flagged: bool = False) -> tuple[str, str]:
    """(model, reason). Disabled with PLANT_ROUTING=0, then always the large model."""
    if os.environ.get("PLANT_ROUTING", "1") != "1":
        return LARGE, "routing off"
    if flagged:
        return LARGE, "suspected_injection"
    if len(question) > 220:
        return LARGE, "long_question"
    for name, rx in RULES:
        if re.search(rx, question, re.IGNORECASE):
            return LARGE, name
    return SMALL, "simple_question"
