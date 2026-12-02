"""The official Israeli time-of-use electricity tariff, turned into numbers the energy calculator can use.

data/real/il_tou_tariff.json is table 5.2-1 of the Electricity Authority's tariff book (July 2026),
checked against the PDF page. A desalination plant draws almost flat load, so the useful figures are
the average price of a kWh for a load that runs all hours, and for a load that stays out of the peak
block. Both are plain arithmetic over the published table: season days x hours in each block.

What is NOT in these figures, and is said wherever they are shown: the capacity component (ILS per
kVA a year), VAT (the table does not state it), and public holidays (counted as ordinary days).
"""

from __future__ import annotations

import json

from . import config

PATH = config.ROOT / "data" / "real" / "il_tou_tariff.json"
DAYS = {"winter": 31 + 31 + 28, "transition": 31 + 30 + 31 + 31 + 30, "summer": 30 + 31 + 31 + 30}
# peak hours a day, and the share of days that have a peak block (weekdays are 5 of 7 in Israel)
PEAK = {"winter": (5, 1.0), "transition": (5, 5 / 7), "summer": (6, 5 / 7)}
LEVELS = {"ehv": ("extra_high_voltage_מתח_עליון", "מתח עליון"),
          "hv": ("high_voltage_מתח_גבוה_all_IEC_consumption", "מתח גבוה")}
SEASON_HE = {"winter": "חורף", "transition": "מעבר", "summer": "קיץ"}


def _table() -> dict | None:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def averages(level: str = "ehv") -> dict | None:
    """ILS per kWh for a flat 24/7 load and for a load that avoids every peak hour, energy component only."""
    t = _table()
    if not t or level not in LEVELS:
        return None
    rates = t["energy_component_agorot_per_kwh"][LEVELS[level][0]]
    flat_cost = flat_hours = off_cost = off_hours = 0.0
    seasons = []
    for s, days in DAYS.items():
        ph, share = PEAK[s]
        peak_h = days * share * ph
        off_h = days * 24 - peak_h
        flat_cost += peak_h * rates[s]["peak"] + off_h * rates[s]["off_peak"]
        flat_hours += days * 24
        off_cost += off_h * rates[s]["off_peak"]
        off_hours += off_h
        seasons.append({"season": SEASON_HE[s], "off_peak_agorot": rates[s]["off_peak"], "peak_agorot": rates[s]["peak"],
                        "peak_hours_year": round(peak_h)})
    return {"level": level, "level_he": LEVELS[level][1],
            "flat_ils_kwh": round(flat_cost / flat_hours / 100, 4),
            "off_peak_only_ils_kwh": round(off_cost / off_hours / 100, 4),
            "peak_hours_year": round(sum(x["peak_hours_year"] for x in seasons)),
            "seasons": seasons}


def summary() -> dict:
    t = _table()
    if not t:
        return {"available": False, "example_ils_kwh": config.ENERGY_TARIFF_ILS_KWH}
    return {"available": True, "example_ils_kwh": config.ENERGY_TARIFF_ILS_KWH,
            "levels": [a for a in (averages("ehv"), averages("hv")) if a],
            "source": "רשות החשמל, ספר התעריפים, לוח 5.2-1 (תעו\"ז לפי רמות מתח)",
            "updated": t["price_table_metadata"]["last_update_date"], "url": t["source_url"], "read_on": t["accessed"],
            "not_included": ["רכיב הקיבולת (₪ ל-kVA לשנה)", "מע\"מ: הלוח לא מציין אם הוא כלול", "חגים נספרו כימים רגילים"],
            "method": "ממוצע משוקלל לעומס קבוע: ימי העונה × שעות פסגה ושפל × התעריף שבלוח. חשבון, בלי מודל."}
