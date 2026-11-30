"""Search the O&M manual and return sections with their ids, or refuse.

Small corpus, so a keyword score is enough and fully explainable. Hebrew
prefixes (ה, ו, ב, ל, מ, ש, כ) are stripped so "בניקוי" matches "ניקוי".
If nothing scores, the answer is an explicit refusal, never a guess.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import config

PREFIXES = ("וה", "שה", "בה", "לה", "מה", "כש", "וב", "ול", "ומ", "ה", "ו", "ב", "ל", "מ", "ש", "כ")
STOP = {"של", "את", "על", "עם", "או", "אם", "כי", "לא", "יש", "זה", "מה", "איך", "מתי", "למה", "צריך", "the", "a", "of", "to"}
REFUSAL = "לא מצאתי את זה בנוהל ההפעלה. אין לי מקור לתשובה, ולכן לא אנחש."


def _norm(word: str) -> str:
    w = word.lower()
    for p in PREFIXES:
        if w.startswith(p) and len(w) - len(p) >= 3:
            return w[len(p):]
    return w


# The manual is Hebrew; models often search in English. A small technical glossary maps the
# English terms to the Hebrew ones, so "intake turbidity" finds OM-4.1. Measured in the eval (S04).
GLOSSARY = {
    "turbidity": "עכירות", "turbid": "עכירות", "intake": "יניקה", "seawater": "ים", "sdi": "sdi",
    "cip": "ניקוי", "cleaning": "ניקוי", "clean": "ניקוי", "membrane": "ממברנות", "membranes": "ממברנות",
    "fouling": "התלכלכות", "normalized": "מנורמלת", "normalization": "נרמול", "flow": "ספיקה", "permeate": "תוצר",
    "pump": "משאבה", "pumps": "משאבה", "efficiency": "נצילות", "energy": "אנרגיה", "sec": "אנרגיה", "power": "אנרגיה",
    "vibration": "רעידות", "bearing": "מיסבים", "erd": "erd", "pressure": "לחץ", "setpoint": "נקודת", "set-point": "נקודת",
    "conductivity": "מוליכות", "sensor": "חיישנים", "sensors": "חיישנים", "drift": "סטייה", "calibration": "כיול",
    "calibrate": "כיול", "lab": "מעבדה", "laboratory": "מעבדה", "salt": "מלחים", "passage": "מעבר",
    "security": "אבטחת", "scada": "בקרה", "plc": "בקרה", "control": "בקרה", "cyber": "אבטחת",
    "work": "עבודה", "order": "הזמנות", "maintenance": "אחזקה", "approval": "אישור", "approve": "אישור",
    "boron": "בורון", "remineralization": "מינרלים", "coagulant": "מקריש", "ferric": "ברזל", "filter": "מסנני",
    "backwash": "שטיפה", "algae": "אצות", "storm": "סערה", "differential": "הפרש", "dp": "הפרש",
}


def _tokens(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[\w\-]+", text):
        lw = w.lower()
        if lw in STOP or len(w) <= 1:
            continue
        out.append(_norm(GLOSSARY.get(lw, lw)))
    return out


def load(path: Path | None = None) -> list[dict]:
    text = Path(path or config.MANUAL_PATH).read_text(encoding="utf-8")
    sections = []
    for block in re.split(r"\n(?=## )", text):
        m = re.match(r"## (OM-[\d.]+) (.+)", block)
        if m:
            body = block.split("\n", 1)[1].strip()
            sections.append({"id": m.group(1), "title": m.group(2).strip(), "text": body})
    return sections


def search(query: str, k: int = 3, path: Path | None = None) -> dict:
    q = set(_tokens(query))
    hits = []
    for s in load(path):
        words = _tokens(s["title"] + " " + s["text"])
        title = set(_tokens(s["title"]))
        score = sum(words.count(t) for t in q) + 3 * len(q & title)
        if score:
            hits.append((score, s))
    hits.sort(key=lambda x: -x[0])
    if not hits or hits[0][0] < 2:
        return {"query": query, "found": False, "answer": REFUSAL, "sections": []}
    return {"query": query, "found": True,
            "sections": [{"id": s["id"], "title": s["title"], "text": s["text"], "score": sc} for sc, s in hits[:k]],
            "instruction": "ענה רק מתוך הסעיפים האלה וציין את מספר הסעיף (למשל OM-3.1)."}
