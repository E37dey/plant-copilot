"""Public facts about seawater desalination in Israel, each with the official source it was read from.

data/real/il_desalination_public.json was collected on 1.12.2026 from the Water Authority, the State
Comptroller and the Ministry of Finance. Nothing here describes the simulated plant: it is the
national context that explains why intake early warning is the first use case worth piloting.
Plants are not named next to simulated data.
"""

from __future__ import annotations

import json

from . import config

PATH = config.ROOT / "data" / "real" / "il_desalination_public.json"


def facts() -> dict:
    try:
        d = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"available": False, "facts": []}
    src = d["sources"]
    ev = d["intake_water_quality_events"]
    y23 = d["national_desalinated_volume_mcm_per_year"]["by_year"].get("2023", {})
    cap = d["totals"]["five_older_plants_concession_capacity_mcm"]
    algae = {x["date"]: x["source"].split(": ", 1)[-1] for x in ev["aug_sep_2026_microalgae_turbidity_event"]["official"]}
    out = [
        {"value": "14", "label": "אירועי זיהום מי ים שהשביתו ייצור במתקני התפלה",
         "detail": "מ-2007 עד סוף 2023: 8 מיקרוביאליים, 4 דלק ושמן, 2 עכירות. ההשבתות נמשכו מכמה שעות ועד חמישה ימים",
         "source": "מבקר המדינה, דוח שנתי 75א (נובמבר 2024), לוח 8", "url": src["comptroller_2024_he"]["url"]},
        {"value": "5 מתוך 6", "label": "מתקנים גדולים שהושבתו בפריחת האצות של סוף אוגוסט 2026",
         "detail": "אצות זעירות עברו את סינון היניקה. החזרה לייצור הייתה חלקית והדרגתית, במשך כמה שבועות",
         "source": "מבקר המדינה, 6.9.2026; רשות המים, 18.11.2026", "url": algae.get("2026-11-18") or algae.get("2026-09-06")},
        {"value": f"{cap['value']}", "label": "מלמ\"ק בשנה: כושר הייצור בהסכמי הזיכיון של חמשת המתקנים הוותיקים",
         "detail": f"נכון ל-{cap['year']}", "source": "מבקר המדינה, דוח שנתי 75א", "url": src["comptroller_2024_he"]["url"]},
    ]
    if y23.get("total"):
        out.append({"value": f"{y23['total']}", "label": "מלמ\"ק מים מותפלים שסופקו בישראל ב-2023",
                    "detail": "סך כל המתקנים הגדולים", "source": "רשות המים, כמויות התפלה לפי שנים", "url": src["WA_volumes_by_year"]["url"]})
    return {"available": True, "read_on": d["accessed"], "facts": out,
            "why": "זה הרקע למקרה השימוש הראשון שהייתי מציע לפיילוט: התרעה מוקדמת על איכות מי הים ביניקה.",
            "note": "עובדות ציבוריות ברמה הארצית, כפי שנקראו מהמקורות. הן לא מתארות את המתקן המדומה שבהדגמה."}
