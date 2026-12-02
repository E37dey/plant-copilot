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
import re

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


# ---------------------------------------------------------------- the rate of one hour (added for the finance screen)
# averages() and summary() above are used by other screens and stay as they are. The functions below price a single
# hour from the same JSON: the season comes from the JSON's month lists, the peak hours from its table 5.1-1 rows
# ("17:00-22:00" = the hours that start at 17, 18, 19, 20 and 21), and the day type from the Israeli week.
_MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
           "november", "december"]
_DAY_TYPES = ("weekday", "friday_and_holiday_eve", "saturday_and_holiday")
_SPAN = re.compile(r"^\s*(\d{1,2}):00\s*-\s*(\d{1,2}):00")
_sched: dict = {}


def day_type(d) -> str:
    """Which row of table 5.1-1 a day uses. Sunday to Thursday are weekdays; Friday and Saturday have their own rows.
    Holidays and holiday eves are defined in a separate regulation and are not in the JSON: they count as the day of
    the week they fall on."""
    wd = d.weekday()  # Monday 0 ... Friday 4, Saturday 5, Sunday 6
    return "friday_and_holiday_eve" if wd == 4 else "saturday_and_holiday" if wd == 5 else "weekday"


def schedule(level: str = "hv") -> dict | None:
    """The table compiled for hour-by-hour pricing, in ILS per kWh. Cached until the JSON file changes."""
    try:
        mtime = PATH.stat().st_mtime
    except OSError:
        return None
    key = (str(PATH), mtime, level)
    if key in _sched:
        return _sched[key]
    t = _table()
    if not t or level not in LEVELS:
        return None
    try:
        rates = t["energy_component_agorot_per_kwh"][LEVELS[level][0]]
        month_season: dict[int, str] = {}
        for k, months in t["seasons"].items():
            for name in months:
                month_season[_MONTHS.index(name.strip().lower()) + 1] = k.split("_")[0]
        peaks: dict[str, dict[str, tuple[int, int] | None]] = {}
        for s in rates:
            peaks[s] = {}
            for dt in _DAY_TYPES:
                m = _SPAN.match(t["peak_hours_local_time"][s][dt])  # "none (all off-peak)" has no span
                peaks[s][dt] = (int(m[1]), int(m[2])) if m else None
        if sorted(month_season) != list(range(1, 13)) or set(month_season.values()) - set(rates):
            return None
    except (KeyError, ValueError, TypeError):
        return None
    out = {"level": level, "level_he": LEVELS[level][1], "month_season": month_season, "peaks": peaks,
           "rates": {s: {"peak": rates[s]["peak"] / 100, "off_peak": rates[s]["off_peak"] / 100} for s in rates}}
    _sched.clear()
    _sched[key] = out
    return out


def rate_at(dt, level: str = "hv", sched: dict | None = None) -> dict | None:
    """The official energy rate of the hour that starts at `dt` (local time), from table 5.2-1 and 5.1-1.
    Energy component only: no capacity component, no VAT; holidays count as ordinary days (see day_type)."""
    sc = sched or schedule(level)
    if not sc:
        return None
    s = sc["month_season"][dt.month]
    dtp = day_type(dt)
    span = sc["peaks"][s][dtp]
    block = "peak" if span and span[0] <= dt.hour < span[1] else "off_peak"
    return {"ils_kwh": sc["rates"][s][block], "season": s, "season_he": SEASON_HE[s], "block": block, "day_type": dtp}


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
