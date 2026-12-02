"""Bring your own data: a CSV exported from a plant historian, analysed by the same code as the simulated plant.

Flow: upload -> preview with a suggested column mapping -> the engineer confirms or corrects it ->
the rows are converted to the plant's units, averaged per hour, and written to a temporary SQLite
historian with the simulator's schema (one file per train, under DATA_DIR/byod/<id>/) -> the
functions in analytics.py run on a read-only connection to it. Nothing here calls a language model.

Honesty rules, enforced in code:
- No value is invented. Gaps stay gaps (no interpolation, no forward fill, no upsampling).
- An analysis runs only when its columns are mapped and there is enough data. Otherwise the report
  names the missing column and why the analysis needs it, or the data condition that was not met.
- analytics.anomalies() runs three checks in one call. When a check has no data (no second
  permeate sensor, no turbidity, no pump power), the historian's `readings` view makes that check
  inert instead of crashing: the second sensor reads as the first (gap 0), turbidity reads as its
  own minimum (never a spike), and the pump model is marked absent. Those checks are then listed
  as "not run". The raw values are kept untouched in the table `readings_raw`.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import secrets
import shutil
import sqlite3
import statistics
import threading
import time
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import analytics, config, historian
from .simulator import SCHEMA

MAX_BYTES = 20 * 1024 * 1024
MAX_TRAINS = 8
MAX_COLUMNS = 400        # a historian export has tens of tags; thousands of columns is a mistake or an attack
MAX_LINE_CHARS = 100_000
PREVIEW_ROWS = 5000
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
SAMPLES = {"clean": "simulated_plant_30d_hourly_SAMPLE.csv", "messy": "messy_export_semicolon_cp1255_SAMPLE.csv"}
_LOCK = threading.Lock()  # one analysis at a time: analytics keeps a module-level pump-model cache

# field -> (Hebrew label, English label, unit kind, why the analytics needs it)
FIELDS: dict[str, tuple[str, str, str, str]] = {
    "feed_pressure": ("לחץ הזנה", "feed pressure", "pressure", "כוח הדחף נטו (NDP) מחושב מלחץ ההזנה"),
    "dp": ("הפרש לחצים", "dP", "pressure", "NDP מחסיר חצי מהפרש הלחצים, והוא גם אחד משלושת סיפי הניקוי"),
    "conc_pressure": ("לחץ תרכיז", "concentrate pressure", "pressure", "ממנו ומלחץ ההזנה מחושב הפרש הלחצים"),
    "perm_flow": ("ספיקת תוצר", "permeate flow", "flow", "הספיקה המתוקנת היא ספיקת התוצר לחלק בכוח הדחף"),
    "feed_flow": ("ספיקת הזנה", "feed flow", "flow", "מודל המשאבה מחשב הספק הידראולי מספיקת ההזנה, ו-recovery נמדד ממנה"),
    "recovery": ("Recovery", "recovery", "ratio", "ממנו ומספיקת התוצר מחושבת ספיקת ההזנה"),
    "feed_cond": ("מוליכות הזנה", "feed conductivity", "cond", "הלחץ האוסמוטי מחושב ממוליכות ההזנה"),
    "perm_cond_1": ("מוליכות תוצר", "permeate conductivity", "cond", "קו הבסיס כולל מעבר מלחים מתוקן (NSP), שמחושב ממוליכות התוצר"),
    "perm_cond_2": ("מוליכות תוצר, חיישן 2", "permeate conductivity, sensor 2", "cond", "בדיקת סטייה צריכה שני חיישנים על אותה נקודה"),
    "feed_temp": ("טמפרטורת הזנה", "feed temperature", "temp", "הנרמול מתקן ל-25°C לפי TCF"),
    "power_kw": ("הספק משאבת לחץ גבוה", "HP pump power", "power", "בלי הספק אין מה להשוות למודל המשאבה"),
    "turbidity": ("עכירות", "turbidity", "ntu", "אירוע יניקה מזוהה מקפיצה בעכירות"),
    "vib_mm_s": ("רעידות משאבה", "pump vibration", "vib", "אות מצב של המשאבה"),
    "bearing_temp_c": ("טמפרטורת מיסבים", "bearing temperature", "temp", "אות מצב של המשאבה"),
}
ROLES = {"timestamp": "זמן", "train": "קו", "status": "סטטוס", "ignore": "לא בשימוש"}

# unit kind -> {unit: factor to the plant's unit}; the first unit is the plant's own
UNITS: dict[str, dict[str, float | None]] = {
    "pressure": {"bar": 1.0, "psi": 0.0689475729, "kPa": 0.01, "MPa": 10.0},
    "flow": {"m3/h": 1.0, "gpm": 0.227124707, "L/min": 0.06, "L/s": 3.6},
    "temp": {"°C": None, "°F": None},
    "cond": {"µS/cm": 1.0, "mS/cm": 1000.0},
    "power": {"kW": 1.0, "MW": 1000.0},
    "ratio": {"%": 1.0, "fraction": 100.0},
    "ntu": {"NTU": 1.0},
    "vib": {"mm/s": 1.0, "in/s": 25.4},
}

# what each analysis needs. "dp" is also met by concentrate pressure, "feed_flow" also by recovery.
ANALYSES: list[tuple[str, str, list[str]]] = [
    ("kpi_recovery", "Recovery", ["perm_flow", "feed_flow"]),
    ("kpi_rejection", "דחיית מלחים", ["perm_cond_1", "feed_cond"]),
    ("kpi_sec", "אנרגיה סגולית (SEC)", ["power_kw", "perm_flow"]),
    ("npf", "ספיקה מתוקנת (NPF)", ["perm_flow", "feed_pressure", "dp", "feed_cond", "feed_temp", "perm_cond_1"]),
    ("forecast", "חיזוי ניקוי CIP", ["perm_flow", "feed_pressure", "dp", "feed_cond", "feed_temp", "perm_cond_1"]),
    ("pump_efficiency", "נצילות משאבת הלחץ הגבוה", ["feed_flow", "perm_flow", "feed_pressure", "dp", "power_kw"]),
    ("sensor_drift", "סטייה בין חיישני מוליכות התוצר", ["perm_cond_1", "perm_cond_2"]),
    ("intake_event", "אירוע עכירות ביניקה", ["turbidity"]),
    ("pump_telemetry", "אותות מצב של המשאבה", ["power_kw", "perm_flow"]),
]
# a running hour enters the analysis only if every mapped one of these has a value in it
CORE = ("perm_flow", "feed_flow", "feed_pressure", "dp", "feed_cond", "feed_temp", "perm_cond_1", "power_kw")


# ---------------------------------------------------------------- storage
def root() -> Path:
    return Path(config.DATA_DIR) / "byod"


def backup_root() -> Path:
    """Removed uploads are moved here, never deleted (DATA_DIR/../backups/byod)."""
    return Path(config.DATA_DIR).parent / "backups" / "byod"


def samples_dir() -> Path:
    return config.ROOT / "data" / "samples"


def _dir(upload_id: str) -> Path:
    if not ID_RE.match(upload_id or ""):
        raise LookupError("מזהה העלאה לא תקין")
    d = root() / upload_id
    if not (d / "meta.json").exists():
        raise LookupError("ההעלאה לא נמצאה")
    return d


def _meta(d: Path) -> dict:
    return json.loads((d / "meta.json").read_text(encoding="utf-8"))


# ---------------------------------------------------------------- reading the file
NA = {"", "na", "n/a", "nan", "null", "none", "-", "--", "#n/a", "#value!", "#ref!", "#div/0!", "#num!", "bad",
      "bad input", "i/o timeout", "no data", "shutdown", "calc failed", "?", "error", "inf", "-inf"}
_NUM = re.compile(r"^([+-]?(?:\d[\d.,]*|[.,]\d+)(?:[eE][+-]?\d+)?)\s*[^\d]{0,12}$")


def decode(data: bytes) -> tuple[str, str]:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16"), "UTF-16"
    if data[:3] == b"\xef\xbb\xbf":
        return data[3:].decode("utf-8", errors="replace"), "UTF-8 עם BOM"
    try:
        return data.decode("utf-8"), "UTF-8"
    except UnicodeDecodeError:
        return data.decode("cp1255", errors="replace"), "cp1255 (Windows עברית)"


def parse_number(s: str | None, decimal_comma: bool) -> tuple[float | None, bool]:
    """(value, not_a_number). Empty and historian error words are missing, not text."""
    if " ".join((s or "").split()).lower() in NA:
        return None, False
    t = (s or "").strip().replace(" ", "").replace(" ", "").replace(" ", "")
    m = _NUM.match(t)
    if not m:
        return None, True
    t = m.group(1)
    if "," in t and "." in t:  # the last one is the decimal separator
        t = t.replace(".", "").replace(",", ".") if t.rfind(",") > t.rfind(".") else t.replace(",", "")
    elif "," in t:
        if decimal_comma or not re.fullmatch(r"[+-]?\d{1,3}(,\d{3})+", t):
            t = t.replace(",", ".")
        else:
            t = t.replace(",", "")
    elif decimal_comma and re.fullmatch(r"[+-]?\d{1,3}(\.\d{3})+", t):
        t = t.replace(".", "")  # 57.600 in a decimal-comma file is fifty-seven thousand
    try:
        v = float(t)
    except ValueError:
        return None, True
    return (v, False) if math.isfinite(v) else (None, False)


_ISO = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})(?:[T ]+(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?)?\s*(?:Z|[+-]\d{2}:?\d{2})?$")
_DMY = re.compile(r"^(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})(?:[ T,]+(\d{1,2}):(\d{2})(?::(\d{2})(?:[.,]\d+)?)?\s*([aApP][mM])?)?$")
TS_KINDS = {"iso": "ISO (yyyy-mm-dd hh:mm)", "dmy": "dd/mm/yyyy hh:mm", "mdy": "mm/dd/yyyy hh:mm",
            "excel": "תאריך Excel (מספר ימים)", "epoch": "Unix (שניות)", "epoch_ms": "Unix (אלפיות שנייה)"}


def _dt(y, mo, d, h=0, mi=0, s=0, ampm=None) -> datetime | None:
    y, mo, d, h, mi, s = (int(x or 0) for x in (y, mo, d, h, mi, s))
    if y < 100:
        y += 2000
    if ampm:
        h = h % 12 + (12 if ampm.lower() == "pm" else 0)
    try:
        return datetime(y, mo, d, h, mi, s)
    except ValueError:
        return None


def parse_ts(s: str | None, kind: str) -> datetime | None:
    t = (s or "").strip()
    if not t:
        return None
    if kind == "iso":
        m = _ISO.match(t)
        return _dt(*m.groups()) if m else None
    if kind in ("dmy", "mdy"):
        m = _DMY.match(t)
        if not m:
            return None
        a, b, y, h, mi, sec, ap = m.groups()
        return _dt(y, b, a, h, mi, sec, ap) if kind == "dmy" else _dt(y, a, b, h, mi, sec, ap)
    v, _ = parse_number(t, decimal_comma="," in t and "." not in t)
    if v is None:
        return None
    try:
        if kind == "excel" and 20000 < v < 80000:
            return (datetime(1899, 12, 30) + timedelta(days=v)).replace(microsecond=0)
        if kind == "epoch" and 1e8 < v < 4e9:
            return datetime.fromtimestamp(v, timezone.utc).replace(tzinfo=None, microsecond=0)
        if kind == "epoch_ms" and 1e11 < v < 4e12:
            return datetime.fromtimestamp(v / 1000, timezone.utc).replace(tzinfo=None, microsecond=0)
    except (OverflowError, OSError, ValueError):
        return None
    return None


def detect_ts_kind(values: list[str]) -> tuple[str, float]:
    """The timestamp format that parses most of the sample, and that share (0..1)."""
    vals = [v.strip() for v in values if v and v.strip()][:500]
    if not vals:
        return "iso", 0.0
    dm = [m.groups() for m in (_DMY.match(v) for v in vals) if m]
    order = "dmy"
    if dm:
        if any(int(g[1]) > 12 for g in dm) and not any(int(g[0]) > 12 for g in dm):
            order = "mdy"
    best = ("iso", 0.0)
    for k in ("iso", order, "excel", "epoch", "epoch_ms"):
        share = sum(1 for v in vals if parse_ts(v, k)) / len(vals)
        if share > best[1]:
            best = (k, share)
    return best


def _sniff(lines: list[str]) -> str:
    best, best_score = ",", -1.0
    for prio, d in enumerate(("\t", ";", "|", ",")):
        counts = [len(r) for r in csv.reader(lines, delimiter=d)]
        if not counts:
            continue
        mode = Counter(counts).most_common(1)[0][0]
        if mode < 2:
            continue
        score = sum(1 for c in counts if c == mode) / len(counts) - prio * 1e-3
        if score > best_score:
            best, best_score = d, score
    return best


_TAG_COL = re.compile(r"^(tag|tag ?name|tagname|name|point|point ?name|signal|variable|parameter|item|תג|שם תג|נקודה|פרמטר|אות)$")
_VAL_COL = re.compile(r"^(value|val|reading|avg|average|ערך|קריאה)$")
_QUAL_COL = re.compile(r"^(quality|q|status|איכות)$")


class Table:
    """The file as strings: header + rows, after decoding, delimiter detection and (for a long
    export) pivoting to one column per tag."""

    def __init__(self, data: bytes, max_rows: int | None = None):
        text, self.encoding = decode(data)
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if not lines:
            raise ValueError("הקובץ ריק")
        if max(len(ln) for ln in lines) > MAX_LINE_CHARS:
            raise ValueError(f"שורה ארוכה מ-{MAX_LINE_CHARS:,} תווים. זה לא נראה כמו ייצוא של Historian")
        try:
            self.delimiter = _sniff(lines[:60])
            rows = list(csv.reader(lines, delimiter=self.delimiter))
        except csv.Error as e:
            raise ValueError(f"הקובץ לא נקרא כ-CSV: {e}") from None
        mode = Counter(len(r) for r in rows[:200]).most_common(1)[0][0]
        if mode < 2:
            raise ValueError("לא זוהו עמודות. צריך קובץ CSV עם מפריד פסיק, נקודה-פסיק או טאב")
        if mode > MAX_COLUMNS:
            raise ValueError(f"{mode:,} עמודות בקובץ. המגבלה היא {MAX_COLUMNS}: ייצא רק את התגים שצריך")
        self.header_line = next(i for i, r in enumerate(rows) if len(r) == mode)
        self.skipped_top = self.header_line
        header = [h.strip().strip("﻿") or f"עמודה {i + 1}" for i, h in enumerate(rows[self.header_line])]
        seen: Counter = Counter()
        for i, h in enumerate(header):  # duplicate header names get a suffix so every column has a key
            seen[h] += 1
            if seen[h] > 1:
                header[i] = f"{h} ({seen[h]})"
        body = rows[self.header_line + 1:]
        self.malformed = sum(1 for r in body if len(r) != mode)
        body = [(r + [""] * mode)[:mode] for r in body]
        self.rows_in_file = len(body)
        if max_rows is not None:
            body = body[:max_rows]
        numeric = [c for r in body[:300] for c in r if re.fullmatch(r"\s*[+-]?\d+[.,]\d+\s*", c)]
        self.decimal_comma = self.delimiter != "," and sum("," in c for c in numeric) > sum("." in c for c in numeric)
        self.layout, self.long_duplicates = "wide", 0
        self.header, self.rows = header, body
        self._maybe_pivot()

    def _maybe_pivot(self) -> None:
        norm = [_norm(h) for h in self.header]
        tag = next((i for i, h in enumerate(norm) if _TAG_COL.match(h)), None)
        val = next((i for i, h in enumerate(norm) if _VAL_COL.match(h)), None)
        if tag is None or val is None or len(self.header) > 6:
            return
        ts = next((i for i, h in enumerate(norm) if i not in (tag, val) and _match_role(h) == "timestamp"), None)
        if ts is None:
            return
        tags = [r[tag].strip() for r in self.rows[:2000] if r[tag].strip()]
        if not tags or len(set(tags)) > 300 or all(parse_number(t, False)[0] is not None for t in tags[:50]):
            return
        extra = [i for i in range(len(self.header)) if i not in (tag, val, ts) and not _QUAL_COL.match(norm[i])]
        train = next((i for i in extra if _match_role(norm[i]) == "train"), None)
        order: list[str] = []
        known: set[str] = set()  # membership in a list made this quadratic in the number of tags
        wide: dict[tuple[str, str], dict[str, str]] = {}
        for r in self.rows:
            t = r[tag].strip()
            if not t:
                continue
            key = (r[ts].strip(), r[train].strip() if train is not None else "")
            if t not in known:
                if len(order) >= MAX_COLUMNS:
                    raise ValueError(f"יותר מ-{MAX_COLUMNS} תגים שונים בקובץ. ייצא רק את התגים שצריך")
                known.add(t)
                order.append(t)
            slot = wide.setdefault(key, {})
            if t in slot:
                self.long_duplicates += 1
            slot[t] = r[val]
        self.header = [self.header[ts]] + ([self.header[train]] if train is not None else []) + order
        self.rows = [[k[0]] + ([k[1]] if train is not None else []) + [v.get(t, "") for t in order] for k, v in wide.items()]
        self.layout = "long"

    def column(self, i: int) -> list[str]:
        return [r[i] for r in self.rows]


# ---------------------------------------------------------------- suggesting the mapping
def _norm(h: str) -> str:
    h = re.sub(r"([a-z]{2,})([A-Z][a-z])", r"\1 \2", h)  # FeedPressure -> Feed Pressure; uScm and kW stay whole
    h = h.lower().replace("³", "3").replace("µ", "u").replace("μ", "u")
    return re.sub(r"[\s_\-./\\()\[\]{}:;#,|]+", " ", h).strip()


_ROLE_RX = [
    ("timestamp", re.compile(r"time|date|\bts\b|זמן|תאריך|שעה|^t$")),
    ("status", re.compile(r"status|\bstate\b|\bmode\b|running|מצב|סטטוס")),
    ("train", re.compile(r"^(train|line|rack|skid|unit|ro|trn|קו|מסילה|יחידה)( (id|name|no|מס|שם))?$|^(מס|שם) קו$")),
]
_P, _F, _C = r"(press|\bpt\b|\bpi\b|לחץ)", r"(flow|\bq\b|\bfi?t\b|ספיק)", r"(cond|\bec\b|\bcit\b|מוליכ)"
_PERM, _FEED = r"(perm|product|prod\b|תוצר|פרמיאט|מים מותפלים)", r"(feed|inlet|raw|sea ?water|הזנה|כניסה|גולמי)"
_FIELD_RX = [
    ("bearing_temp_c", [r"bearing|מיסב"]),
    ("vib_mm_s", [r"vib|רעיד"]),
    ("turbidity", [r"turb|\bntu\b|עכיר"]),
    ("recovery", [r"recov|השבה|ריקברי|\brec\b"]),
    ("perm_cond_2", [_PERM + ".*" + _C + r".*(\b2\b|sensor ?2|חיישן ?2|backup|redund|גיבוי)",
                     _C + ".*" + _PERM + r".*(\b2\b|sensor ?2|חיישן ?2)"]),
    ("perm_cond_1", [_PERM + ".*" + _C, _C + ".*" + _PERM, _PERM + r".*\btds\b"]),
    ("feed_cond", [_FEED + ".*" + _C, _C + ".*" + _FEED]),
    ("dp", [r"\bdp\b|\bd p\b|delta ?p\b|Δp|diff\w* ?press|press\w* ?drop|הפרש ?לחצ|מפל ?לחץ|\bdpt\b"]),
    ("conc_pressure", [r"(conc|brine|reject|תרכיז|תמלחת)" + ".*" + _P, _P + ".*(conc|brine|reject|תרכיז|תמלחת)"]),
    ("feed_pressure", [_FEED + ".*" + _P, _P + ".*" + _FEED, r"(\bhp\b|high press|discharge|לחץ גבוה).*" + _P,
                       r"^(pressure|press|לחץ)( \w+)?$"]),
    ("perm_flow", [_PERM + ".*" + _F, _F + ".*" + _PERM]),
    ("feed_flow", [_FEED + ".*" + _F, _F + ".*" + _FEED]),
    ("power_kw", [r"power|\bkw\b|\bmw\b|הספק"]),
    ("feed_temp", [r"temp|טמפ|^t$"]),
]
_TRAIN_TOKEN = re.compile(r"\b(?:train|line|rack|skid|ro|trn|קו|מסילה)\s?([a-z]|\d{1,2})\b")


def _match_role(n: str) -> str | None:
    for role, rx in _ROLE_RX:
        if rx.search(n):
            return role
    return None


def _match_field(n: str) -> str | None:
    for f, rxs in _FIELD_RX:
        if any(re.search(rx, n) for rx in rxs):
            return f
    return None


def _unit_from_name(raw: str, kind: str) -> str | None:
    n = " " + _norm(raw) + " "
    low = raw.lower()
    if kind == "pressure":
        for u, rx in (("psi", r" psi"), ("kPa", r" kpa "), ("MPa", r" mpa "), ("bar", r" bar")):
            if re.search(rx, n):
                return u
    if kind == "flow":
        if "gpm" in n:
            return "gpm"
        if re.search(r" (l min|lpm|l m) ", n):
            return "L/min"
        if re.search(r" (l s|lps) ", n):
            return "L/s"
        if re.search(r"m3|cmh|קוב", n):
            return "m3/h"
    if kind == "temp":
        if re.search(r"°f|degf|deg f|fahrenheit", low) or re.search(r" f $", n):
            return "°F"
        if re.search(r"°c|degc|deg c|celsius|צלזיוס", low) or re.search(r" c $", n):
            return "°C"
    if kind == "cond":
        if re.search(r" ms( cm)? ", n) or "mscm" in n:
            return "mS/cm"
        if re.search(r" (us|uscm|usiemens)( cm)? ", n) or "uscm" in n:
            return "µS/cm"
    if kind == "power":
        if re.search(r" mw ", n):
            return "MW"
        if re.search(r" kw ", n):
            return "kW"
    if kind == "ratio":
        if "%" in raw or re.search(r" (pct|percent|אחוז) ", n):
            return "%"
        if "frac" in n:
            return "fraction"
    if kind == "vib" and re.search(r" (in s|ips) ", n):
        return "in/s"
    return None


def _unit_from_values(field: str, kind: str, med: float | None) -> str | None:
    if med is None:
        return None
    if field == "feed_pressure" and med > 100:
        return "psi"
    if (field == "dp" and med > 8) or (field == "conc_pressure" and med > 100):
        return "psi"
    if kind == "temp" and med > 45 and field == "feed_temp":
        return "°F"
    if field == "feed_cond" and med < 200:
        return "mS/cm"
    if field in ("perm_cond_1", "perm_cond_2") and med < 3:
        return "mS/cm"
    if field == "recovery" and med <= 1:
        return "fraction"
    if field == "power_kw" and med < 20:
        return None  # MW or a small plant in kW: the engineer decides
    return None


_RUN = re.compile(r"^(run|running|on|online|operating|operation|in service|production|prod|auto|1|true|yes|בפעולה|פעיל|ייצור|עובד|פועל)$")
_CIP = re.compile(r"cip|clean|chemical|ניקוי|שטיפה כימית")


def status_class(s: str) -> str:
    t = (s or "").strip().lower()
    if not t:
        return "unknown"
    if _CIP.search(t):
        return "CIP"
    if _RUN.match(t):
        return "RUN"
    if re.match(r"^(stop|stopped|off|offline|standby|stand by|idle|shutdown|trip|tripped|fault|0|false|no|flush|"
                r"עצור|כבוי|המתנה|מושבת|תקלה|הדחה|שטיפה)$", t):
        return "STOP"
    return "unknown"


def _col_stats(tbl: Table, i: int) -> dict:
    vals = tbl.column(i)
    n = len(vals) or 1
    nums, empty, text = [], 0, []
    for v in vals:
        x, bad = parse_number(v, tbl.decimal_comma)
        if x is not None:
            nums.append(x)
        elif bad:
            text.append(v.strip())
        else:
            empty += 1
    return {"n": len(vals), "numeric": len(nums), "numbers": nums, "empty_pct": round(100 * empty / n, 1),
            "text": text, "distinct_text": len(set(text)), "median": statistics.median(nums) if nums else None}


_SIDE = re.compile(r"^([a-z]|\d{1,2}) | ([a-z]|\d{1,2})$")


def suggest(tbl: Table) -> dict:
    """Column-by-column suggestion: role or field, unit, train label, and why."""
    cols = []
    stats = [_col_stats(tbl, i) for i in range(len(tbl.header))]
    ts_share = [detect_ts_kind(tbl.column(i)[:300]) for i in range(len(tbl.header))]
    for i, h in enumerate(tbl.header):
        n, st = _norm(h), stats[i]
        role, field, reason = _match_role(n), None, "לפי שם העמודה"
        if role == "timestamp" and ts_share[i][1] < 0.6:
            role = None
        if role == "train" and (st["distinct_text"] > 20 or st["numeric"] > 0.95 * st["n"] and len(set(st["numbers"])) > 20):
            role = None
        if role == "status" and st["numeric"] > 0.95 * st["n"] and not set(st["numbers"]) <= {0.0, 1.0}:
            role = None
        if role is None and ts_share[i][0] in ("iso", "dmy", "mdy") and ts_share[i][1] >= 0.9                 and not any(c["role"] == "timestamp" for c in cols):
            role, reason = "timestamp", "לפי התוכן: ערכי זמן"
        train = None
        if role in (None, "status"):
            tm = _TRAIN_TOKEN.search(n)
            if tm:
                train = tm.group(1).upper()
                n = (n[:tm.start()] + " " + n[tm.end():]).strip()
        if role is None:
            field = _match_field(n)
            if field is None:
                reason = "לא זוהה. בחר ידנית, או השאר לא בשימוש"
        unit, unit_reason = None, None
        if field:
            kind = FIELDS[field][2]
            unit = _unit_from_name(h, kind)
            unit_reason = "לפי הכותרת" if unit else None
            if unit is None:
                unit = _unit_from_values(field, kind, st["median"])
                unit_reason = "לפי טווח הערכים" if unit else None
            if unit is None:
                unit, unit_reason = next(iter(UNITS[kind])), "ברירת מחדל"
        cols.append({"column": h, "role": role or ("field" if field else "ignore"), "field": field, "unit": unit,
                     "unit_reason": unit_reason, "train": train, "reason": reason, "_n": n,
                     "sample": [v for v in tbl.column(i)[:200] if v.strip()][:4],
                     "empty_pct": st["empty_pct"], "numeric_pct": round(100 * st["numeric"] / (st["n"] or 1), 1)})
    # "A feed press", "B feed press": the same field twice, told apart by a letter or number at either end
    groups: dict[str, list[dict]] = defaultdict(list)
    for c in cols:
        key = c["field"] if c["role"] == "field" else "status" if c["role"] == "status" else None
        if key and c["train"] is None:
            groups[key].append(c)
    for cs in groups.values():
        if len(cs) < 2:
            continue
        toks = [(m.group(1) or m.group(2)).upper() if m else None for m in (_SIDE.search(c["_n"]) for c in cs)]
        if all(toks) and len(set(toks)) == len(toks):
            for c, t in zip(cs, toks):
                c.update(train=t, reason="לפי שם העמודה, והקו מתוך השם")
    for role in ("timestamp", "train"):
        for c in [c for c in cols if c["role"] == role][1:]:
            c.update(role="ignore", reason="כבר נבחרה עמודה לתפקיד הזה")
    sts = [c for c in cols if c["role"] == "status"]
    if len(sts) > 1 and not all(c["train"] for c in sts):
        for c in sts[1:]:
            c.update(role="ignore", reason="כבר נבחרה עמודה לתפקיד הזה", train=None)
    seen = set()  # one field per train: a second column for the same field and train is left for the engineer
    for c in cols:
        if c["field"]:
            k = (c["field"], c["train"])
            if k in seen:
                c.update(role="ignore", reason=f"כפילות: {FIELDS[c['field']][0]} כבר ממופה לעמודה אחרת", field=None, unit=None)
            seen.add(k)
    if any(c["role"] == "train" for c in cols):  # a train column wins over labels in the names
        for c in cols:
            c["train"] = None
    for c in cols:
        del c["_n"]
    ts_col = next((i for i, c in enumerate(cols) if c["role"] == "timestamp"), None)
    ts_kind = ts_share[ts_col][0] if ts_col is not None else "iso"
    return {"columns": cols, "ts_kind": ts_kind, "ts_kind_he": TS_KINDS.get(ts_kind, ts_kind)}


def mapping_from_suggestion(sug: dict) -> dict:
    """The mapping the analysis takes. A status column per train goes in `columns` as field "status"."""
    cols = sug["columns"]
    pick = lambda r: next((c["column"] for c in cols if c["role"] == r), None)  # noqa: E731
    per_train = [c for c in cols if c["role"] == "status" and c["train"]]
    return {"timestamp": pick("timestamp"), "train_column": pick("train"), "status_column": None if per_train else pick("status"),
            "columns": [{"column": c["column"], "field": c["field"], "unit": c["unit"], "train": c["train"]}
                        for c in cols if c["role"] == "field"]
                       + [{"column": c["column"], "field": "status", "unit": None, "train": c["train"]} for c in per_train]}


def fields_catalog() -> list[dict]:
    return [{"field": k, "he": v[0], "en": v[1], "kind": v[2], "units": list(UNITS[v[2]]), "why": v[3]}
            for k, v in FIELDS.items()]


# ---------------------------------------------------------------- upload, list, delete
def _safe_name(name: str) -> str:
    return re.sub(r"[^\w.\-א-ת ]", "_", name or "upload.csv")[:80]


def save_upload(data: bytes, filename: str, user: dict, sample: str | None = None) -> dict:
    """Check, store and preview a CSV. Nothing is kept if the file cannot be read as a table."""
    if not (filename or "").lower().endswith(".csv"):
        raise ValueError("רק קובץ CSV (סיומת .csv)")
    if len(data) > MAX_BYTES:
        raise ValueError(f"הקובץ גדול מ-{MAX_BYTES // (1024 * 1024)}MB")
    if not data.strip():
        raise ValueError("הקובץ ריק")
    if b"\x00" in data[:4096] and data[:2] not in (b"\xff\xfe", b"\xfe\xff"):
        raise ValueError("זה לא נראה כמו קובץ טקסט CSV")
    tbl = Table(data, max_rows=PREVIEW_ROWS)  # raises ValueError when there is no table in it
    if not tbl.rows:
        raise ValueError("אין שורות נתונים מתחת לכותרת")
    uid = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    d = root() / uid
    d.mkdir(parents=True, exist_ok=False)
    (d / "source.csv").write_bytes(data)
    meta = {"id": uid, "filename": _safe_name(filename), "bytes": len(data), "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "by": user.get("name"), "sample": sample}
    (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    return preview(uid)


def save_sample(which: str, user: dict) -> dict:
    if which not in SAMPLES:
        raise ValueError("קובץ דוגמה לא מוכר")
    p = samples_dir() / SAMPLES[which]
    if not p.exists():
        raise LookupError("קובץ הדוגמה חסר בתיקייה data/samples")
    return save_upload(p.read_bytes(), p.name, user, sample=which)


_PREVIEWS: dict = {}  # upload id -> (file and report mtimes, the preview). Every viewer GET used to re-parse the file


def preview(upload_id: str) -> dict:
    d = _dir(upload_id)
    src, rp = d / "source.csv", d / "report.json"
    stamp = (src.stat().st_mtime_ns, src.stat().st_size, rp.stat().st_mtime_ns if rp.exists() else 0,
             (d / "meta.json").stat().st_mtime_ns if (d / "meta.json").exists() else 0)
    hit = _PREVIEWS.get(upload_id)
    if hit and hit[0] == stamp:
        return hit[1]
    out = _preview(upload_id, d)
    if len(_PREVIEWS) > 32:
        _PREVIEWS.clear()
    _PREVIEWS[upload_id] = (stamp, out)
    return out


def _preview(upload_id: str, d: Path) -> dict:
    data = (d / "source.csv").read_bytes()
    tbl = Table(data, max_rows=PREVIEW_ROWS)
    sug = suggest(tbl)
    warnings = []
    if tbl.skipped_top:
        warnings.append(("שורה אחת מעל הכותרת דולגה" if tbl.skipped_top == 1 else f"{tbl.skipped_top} שורות מעל הכותרת דולגו") + " (כנראה פרטי ייצוא)")
    if tbl.malformed:
        warnings.append(("שורה אחת" if tbl.malformed == 1 else f"{tbl.malformed} שורות") + " עם מספר עמודות שונה מהכותרת")
    if tbl.long_duplicates:
        warnings.append(f"{tbl.long_duplicates} ערכים כפולים לאותו תג ואותו זמן; נשמר האחרון")
    if not any(c["role"] == "timestamp" for c in sug["columns"]):
        warnings.append("לא זוהתה עמודת זמן. בחר אותה ידנית")
    if tbl.rows_in_file > PREVIEW_ROWS:
        warnings.append(f"ההצעה מבוססת על {PREVIEW_ROWS:,} השורות הראשונות. הניתוח קורא את כל הקובץ")
    meta = _meta(d)
    rep = d / "report.json"
    return {"id": upload_id, "meta": meta,
            "format": {"encoding": tbl.encoding, "delimiter": {"\t": "טאב", ";": "נקודה-פסיק", ",": "פסיק", "|": "קו אנכי"}[tbl.delimiter],
                       "decimal_comma": tbl.decimal_comma, "layout": tbl.layout,
                       "layout_he": "ארוך: תג, זמן, ערך (הומר לעמודה לכל תג)" if tbl.layout == "long" else "רחב: עמודה לכל תג",
                       "rows": tbl.rows_in_file, "columns": len(tbl.header), "ts_kind": sug["ts_kind"], "ts_kind_he": sug["ts_kind_he"]},
            "columns": sug["columns"], "mapping": json.loads(rep.read_text(encoding="utf-8"))["mapping"] if rep.exists() else mapping_from_suggestion(sug),
            "suggested": mapping_from_suggestion(sug), "head": [r for r in tbl.rows[:6]], "header": tbl.header,
            "fields": fields_catalog(), "roles": ROLES, "warnings": warnings, "analysed": rep.exists()}


def list_uploads() -> list[dict]:
    out = []
    if not root().exists():
        return out
    for d in sorted(root().iterdir(), reverse=True):
        if not (d / "meta.json").exists() or not ID_RE.match(d.name):
            continue
        m = _meta(d)
        rep = d / "report.json"
        if rep.exists():
            r = json.loads(rep.read_text(encoding="utf-8"))
            m.update(analysed_at=r.get("analysed_at"), trains=[t["label"] for t in r.get("trains", [])],
                     findings=len(r.get("anomalies", [])), ran=sum(1 for a in r.get("analyses", []) if a["status"] != "not_run"),
                     of=len(r.get("analyses", [])))
        out.append(m)
    return out


def delete(upload_id: str) -> str:
    """Move the upload folder to backups/byod. Never a hard delete."""
    d = _dir(upload_id)
    dest = backup_root() / f"{upload_id}-removed-{time.strftime('%Y%m%d-%H%M%S')}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(d), str(dest))
    return dest.relative_to(Path(config.DATA_DIR).parent).as_posix()


def report(upload_id: str) -> dict:
    p = _dir(upload_id) / "report.json"
    if not p.exists():
        raise LookupError("הקובץ עוד לא נותח")
    return json.loads(p.read_text(encoding="utf-8"))


TEMPLATE_HEADER = ["timestamp", "train", "status", "feed_pressure_bar", "dp_bar", "feed_flow_m3h", "perm_flow_m3h",
                   "feed_cond_uScm", "perm_cond_1_uScm", "perm_cond_2_uScm", "feed_temp_C", "turbidity_NTU", "power_kW",
                   "vibration_mm_s", "bearing_temp_C"]


def template_csv() -> str:
    """Header with the recommended names and units, and two example rows (example values, not plant data)."""
    rows = [TEMPLATE_HEADER,
            ["2026-11-01 00:00", "A", "RUN", "62.4", "1.21", "400.0", "180.0", "57600", "262.0", "263.0", "24.1", "0.62", "2050", "2.01", "60.1"],
            ["2026-11-01 01:00", "A", "RUN", "62.5", "1.22", "399.5", "179.8", "57580", "262.5", "263.1", "24.0", "0.61", "2052", "2.02", "60.0"]]
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(rows)
    return buf.getvalue()


# ---------------------------------------------------------------- analysis
def _convert(v: float | None, kind: str, unit: str) -> float | None:
    if v is None:
        return None
    if kind == "temp":
        return (v - 32.0) * 5.0 / 9.0 if unit == "°F" else v
    return v * UNITS[kind][unit]


def _validate(mapping: dict, header: list[str]) -> tuple[int, int | None, int | None, list[tuple], dict[str | None, int]]:
    idx = {h: i for i, h in enumerate(header)}
    ts = mapping.get("timestamp")
    if not ts or ts not in idx:
        raise ValueError("צריך לבחור עמודת זמן")
    tr, stc = mapping.get("train_column") or None, mapping.get("status_column") or None
    for c in (tr, stc):
        if c and c not in idx:
            raise ValueError(f"העמודה '{c}' לא קיימת בקובץ")
    cols, seen, status_cols = [], set(), {}
    for c in mapping.get("columns") or []:
        f, col = c.get("field"), c.get("column")
        if col not in idx:
            raise ValueError(f"העמודה '{col}' לא קיימת בקובץ")
        if f == "status":  # a status column for one train (a wide export with a run tag per train)
            label = (c.get("train") or "").strip().upper()[:20] or None
            if stc or tr or label in status_cols:
                raise ValueError("עמודת סטטוס לכל קו מתאימה רק לקובץ בלי עמודת קו ובלי עמודת סטטוס כללית")
            status_cols[label] = idx[col]
            continue
        if f not in FIELDS:
            raise ValueError(f"שדה לא מוכר: {f}")
        kind = FIELDS[f][2]
        unit = c.get("unit") or next(iter(UNITS[kind]))
        if unit not in UNITS[kind]:
            raise ValueError(f"יחידה {unit} לא מתאימה ל{FIELDS[f][0]}. אפשר: {', '.join(UNITS[kind])}")
        label = (c.get("train") or "").strip().upper()[:20] or None
        if tr and label:
            raise ValueError("בחרת עמודת קו וגם תווית קו לעמודות. צריך אחד מהשניים")
        if (f, label) in seen:
            raise ValueError(f"{FIELDS[f][0]} ממופה פעמיים" + (f" לקו {label}" if label else ""))
        seen.add((f, label))
        cols.append((idx[col], f, kind, unit, label, col))
    if not cols:
        raise ValueError("לא מופתה אף עמודת מדידה")
    return idx[ts], (idx[tr] if tr else None), (idx[stc] if stc else None), cols, status_cols


def _have(fields: set[str]) -> set[str]:
    """Mapped fields plus the ones that can be derived from mapped ones."""
    h = set(fields)
    if "dp" not in h and {"conc_pressure", "feed_pressure"} <= h:
        h.add("dp")
    if "feed_flow" not in h and {"recovery", "perm_flow"} <= h:
        h.add("feed_flow")
    return h


def _missing(need: list[str], have: set[str]) -> list[dict]:
    out = []
    for f in need:
        if f in have:
            continue
        he = FIELDS[f][0]
        if f == "dp":
            he = "הפרש לחצים (או לחץ תרכיז)"
        if f == "feed_flow":
            he = "ספיקת הזנה (או Recovery)"
        out.append({"field": f, "he": he, "why": FIELDS[f][3]})
    return out


def _ts(dt: datetime) -> str:
    return dt.isoformat(timespec="minutes")


def _build_db(path: Path, label: str, hours: list[tuple[datetime, str, dict]], turb_fill: float | None, source: str) -> None:
    con = sqlite3.connect(path)
    try:
        con.executescript(SCHEMA)
        con.execute("ALTER TABLE readings RENAME TO readings_raw")
        cols = [r[1] for r in con.execute("PRAGMA table_info(readings_raw)")]
        sel = []
        for c in cols:
            if c == "perm_cond_2":
                sel.append("COALESCE(perm_cond_2, perm_cond_1) AS perm_cond_2")
            elif c == "turbidity":
                sel.append(f"COALESCE(turbidity, {float(turb_fill or 0.0)!r}) AS turbidity")
            else:
                sel.append(c)
        # The view analytics reads. Where the file has no second sensor or no turbidity, those two checks
        # read neutral values and are reported as not run; readings_raw keeps the file's values as they are.
        con.execute(f"CREATE VIEW readings AS SELECT {', '.join(sel)} FROM readings_raw")
        names = [c for c in cols if c not in ("ts", "train", "status")]
        recs = []
        for ts, status, v in hours:
            rec = {"ts": _ts(ts), "train": "A", "status": status, "sea_source": "file"}
            rec.update({k: (round(v[k], 4) if v.get(k) is not None else None) for k in names if k != "sea_source"})
            recs.append(tuple(rec.get(c) for c in cols))
        con.executemany(f"INSERT INTO readings_raw ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", recs)
        prev = None
        for ts, status, _ in hours:  # a CIP event at the first hour of each cleaning, as the simulator writes it
            if status == "CIP" and prev != "CIP":
                con.execute("INSERT INTO events VALUES (?,?,?,?,?)", (_ts(ts), "A", "CIP", "ניקוי לפי עמודת הסטטוס בקובץ", None))
            prev = status
        for k, v in {"start": _ts(hours[0][0]), "clock": _ts(hours[-1][0] + timedelta(hours=1)), "sea_source": "file",
                     "source_file": source, "train_label": label}.items():
            con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (k, v))
        con.commit()
    finally:
        con.close()


@contextmanager
def _pump_cache(con: sqlite3.Connection, allow: bool):
    """analytics.pump_model caches by (first timestamp, train). Keep this file's model out of the
    shared cache, and when the pump columns are missing mark the model absent so anomalies() skips
    the pump check instead of fitting on empty values."""
    first = con.execute("SELECT MIN(ts) FROM readings").fetchone()[0]
    keys = [(first, "A"), (first, "B")]
    saved = {k: analytics._PUMP_CACHE[k] for k in keys if k in analytics._PUMP_CACHE}
    for k in keys:
        analytics._PUMP_CACHE.pop(k, None)
    analytics._PUMP_CACHE[(first, "B")] = None
    if not allow:
        analytics._PUMP_CACHE[(first, "A")] = None
    try:
        yield
    finally:
        for k in keys:
            analytics._PUMP_CACHE.pop(k, None)
        analytics._PUMP_CACHE.update(saved)


def _kpis(con: sqlite3.Connection, have: set[str], mapped: set[str]) -> dict:
    rs = historian.rows(con, "SELECT * FROM readings WHERE train='A' AND status='RUN' ORDER BY ts DESC LIMIT 24")
    if not rs:
        return {}
    avg = {}
    for k in rs[0]:
        vals = [r[k] for r in rs if isinstance(r[k], (int, float))]
        avg[k] = statistics.mean(vals) if vals else None
    r = dict(avg)
    # analytics.kpis divides only by inputs that are present: hide what the file does not have
    if "feed_flow" not in have:
        r["feed_flow"] = None
    if "perm_cond_1" not in have or "feed_cond" not in have:
        r["feed_cond"] = None
    if "power_kw" not in have:
        r["power_kw"] = 0.0
    k = analytics.kpis(r)
    drop = {"sec_kwh_m3": "power_kw" not in have, "feed_pressure_bar": "feed_pressure" not in have, "dp_bar": "dp" not in have,
            "perm_flow_m3h": "perm_flow" not in have, "feed_temp_c": "feed_temp" not in have,
            "turbidity_ntu": "turbidity" not in mapped}
    out = {key: (round(v, 3) if isinstance(v, float) else v) for key, v in k.items() if v is not None and not drop.get(key)}
    out["hours"] = len(rs)
    out["until"] = rs[0]["ts"]
    return out


def analyse(upload_id: str, mapping: dict, user: dict) -> dict:
    """Run the plant analytics on the uploaded file with the given column mapping."""
    d = _dir(upload_id)
    meta = _meta(d)
    tbl = Table((d / "source.csv").read_bytes())
    ts_i, tr_i, st_i, cols, st_cols = _validate(mapping, tbl.header)
    has_status = st_i is not None or bool(st_cols)
    mapped = {c[1] for c in cols}
    have = _have(mapped)
    ts_kind, ts_share = detect_ts_kind(tbl.column(ts_i)[:500])
    labels_cols = sorted({c[4] for c in cols if c[4]} | {k for k in st_cols if k})

    # 1. parse every row: timestamp, train, status, values in the plant's units
    miss = {c[5]: [0, 0] for c in cols}  # column -> [missing, not a number]
    bad_ts, bad_examples = 0, []
    raw_ts: dict[str, list[datetime]] = defaultdict(list)
    seen_keys: set = set()
    duplicates = 0
    agg: dict[tuple[str, datetime], dict] = {}
    unknown_status: Counter = Counter()
    for row in tbl.rows:
        ts = parse_ts(row[ts_i], ts_kind)
        if ts is None:
            bad_ts += 1
            if len(bad_examples) < 3 and row[ts_i].strip():
                bad_examples.append(row[ts_i].strip()[:30])
            continue
        if tr_i is not None:
            labels = [(row[tr_i].strip().upper()[:20] or "?")]
        else:
            labels = labels_cols or ["1"]
        vals: dict[str, dict[str, float | None]] = {lb: {} for lb in labels}
        for i, f, kind, unit, lb, name in cols:
            v, nonnum = parse_number(row[i], tbl.decimal_comma)
            if v is None:
                miss[name][0] += 1
                miss[name][1] += int(nonnum)
            v = _convert(v, kind, unit)
            for t in ([lb] if lb else labels):
                if t in vals:
                    vals[t][f] = v
        hour = ts.replace(minute=0, second=0, microsecond=0)
        for lb in labels:
            si = st_i if st_i is not None else st_cols.get(lb, st_cols.get(None))
            st = status_class(row[si]) if si is not None else None
            if st == "unknown" and row[si].strip():
                unknown_status[row[si].strip()[:30]] += 1
            raw_ts[lb].append(ts)
            if (lb, ts) in seen_keys:
                duplicates += 1
            seen_keys.add((lb, ts))
            a = agg.setdefault((lb, hour), {"n": 0, "sum": defaultdict(float), "cnt": Counter(), "st": Counter()})
            a["n"] += 1
            for f, v in vals[lb].items():
                if v is not None:
                    a["sum"][f] += v
                    a["cnt"][f] += 1
            if st:
                a["st"][st] += 1
    trains = sorted(raw_ts)
    if not trains:
        raise ValueError("אף שורה לא נקראה: עמודת הזמן לא בפורמט מוכר" + (f" (למשל: {bad_examples[0]})" if bad_examples else ""))
    if len(trains) > MAX_TRAINS:
        raise ValueError(f"נמצאו {len(trains)} קווים. אפשר עד {MAX_TRAINS}. האם נבחרה עמודת הקו הנכונה?")

    # 2. per train: sort, interval, gaps, hourly means, status per hour
    q_trains, notes, assumptions = [], [], []
    per_train_hours: dict[str, list[tuple[datetime, str, dict]]] = {}
    intervals, unsorted = [], 0
    for lb in trains:
        ts_list = raw_ts[lb]
        unsorted += sum(1 for a, b in zip(ts_list, ts_list[1:]) if b < a)
        uniq = sorted(set(ts_list))
        diffs = [(b - a).total_seconds() / 60 for a, b in zip(uniq, uniq[1:])]
        interval = statistics.median(diffs) if diffs else None
        if interval:
            intervals.append(interval)
        hours = sorted(h for (t, h) in agg if t == lb)
        step = max(60.0, interval or 60.0)
        gaps = []
        for a, b in zip(hours, hours[1:]):
            gap_min = (b - a).total_seconds() / 60
            if gap_min > 1.5 * step:
                gaps.append({"from": _ts(a), "to": _ts(b), "missing_hours": int(round((gap_min - step) / 60))})
        rows_h = []
        perm_med = None
        lb_status = st_i is not None or lb in st_cols or None in st_cols
        if "perm_flow" in mapped and not lb_status:
            pf = [agg[(lb, h)]["sum"]["perm_flow"] / agg[(lb, h)]["cnt"]["perm_flow"] for h in hours if agg[(lb, h)]["cnt"]["perm_flow"]]
            pos = [v for v in pf if v > 0]
            perm_med = statistics.median(pos) if pos else None
        counts = Counter()
        for h in hours:
            a = agg[(lb, h)]
            v = {f: a["sum"][f] / a["cnt"][f] for f in a["cnt"]}
            if "dp" not in v and "dp" not in mapped and v.get("feed_pressure") is not None and v.get("conc_pressure") is not None:
                v["dp"] = v["feed_pressure"] - v["conc_pressure"]
            if "feed_flow" not in mapped and v.get("perm_flow") is not None and v.get("recovery"):
                v["feed_flow"] = v["perm_flow"] / (v["recovery"] / 100.0)
            if lb_status:
                s = a["st"]
                status = "CIP" if s["CIP"] else "RUN" if s["RUN"] and s["RUN"] >= a["n"] - s["RUN"] else "STOP"
            elif perm_med is not None:
                status = "RUN" if (v.get("perm_flow") or 0) > 0.2 * perm_med else "STOP"
            else:
                status = "RUN"
            if status == "RUN" and "perm_flow" in mapped and v.get("perm_flow") is not None and v["perm_flow"] <= 0:
                status = "STOP"
                counts["zero_flow"] += 1
            if status == "RUN" and (any(v.get(f) is None for f in CORE if f in have)
                                    or ("feed_cond" in have and (v.get("feed_cond") or 0) <= 0)):
                status = "GAP"  # running, but a value the analysis needs is missing in this hour
            counts[status] += 1
            rows_h.append((h, status, v))
        per_train_hours[lb] = rows_h
        q_trains.append({"label": lb, "rows": len(ts_list), "hours": len(hours), "run_hours": counts["RUN"],
                         "cip_hours": counts["CIP"], "stop_hours": counts["STOP"], "excluded_hours": counts["GAP"],
                         "zero_flow_hours": counts["zero_flow"], "interval_min": round(interval, 1) if interval else None,
                         "from": _ts(uniq[0]), "to": _ts(uniq[-1]), "gaps": len(gaps),
                         "missing_hours": sum(g["missing_hours"] for g in gaps), "longest_gaps": sorted(gaps, key=lambda g: -g["missing_hours"])[:3]})
    t0 = min(min(raw_ts[lb]) for lb in trains)
    t1 = max(max(raw_ts[lb]) for lb in trains)
    span_days = (t1 - t0).total_seconds() / 86400
    interval = statistics.median(intervals) if intervals else None
    if interval and interval < 59:
        notes.append(f"מרווח הדגימה {interval:g} דקות: הערכים מוצעו לממוצע שעתי, כמו ב-Historian של המתקן המדומה")
    if interval and interval > 61:
        notes.append(f"מרווח הדגימה {interval:g} דקות, גדול משעה. לא הושלמו ערכים: חלונות הניתוח (48, 72 שעות) נספרים בשורות, ולכן הם ארוכים יותר בזמן")
    if unsorted:
        notes.append(f"הקובץ לא היה ממוין לפי זמן ({unsorted} מעברים אחורה). מוין לפני הניתוח")
    if duplicates:
        notes.append(("שורה אחת" if duplicates == 1 else f"{duplicates} שורות") + " עם זמן שכבר הופיע לאותו קו. מוצעו יחד עם הקודמות")
    if not has_status:
        notes.append("אין עמודת סטטוס: שעה עם ספיקת תוצר מתחת ל-20% מהחציון נחשבת עצירה. ניקויי CIP לא ידועים")
    elif unknown_status:
        notes.append("ערכי סטטוס שלא זוהו, נחשבו לא בפעולה: " + ", ".join(f"{k} ({n})" for k, n in unknown_status.most_common(5)))
    if "dp" not in mapped and "dp" in have:
        assumptions.append("הפרש הלחצים חושב: לחץ הזנה פחות לחץ תרכיז")
    if "feed_flow" not in mapped and "feed_flow" in have:
        assumptions.append("ספיקת ההזנה חושבה: ספיקת תוצר לחלק ב-Recovery")
    if "feed_flow" not in have:
        assumptions.append("אין ספיקת הזנה: הנרמול מניח recovery של 45% בחישוב הלחץ האוסמוטי")
    if tr_i is None and not labels_cols:
        notes.append("אין עמודת קו: כל הקובץ נותח כקו אחד")

    # 3. one temporary historian per train, same schema as the simulator, then the analytics
    turb_vals = [v["turbidity"] for lb in trains for _, _, v in per_train_hours[lb] if v.get("turbidity") is not None]
    turb_fill = min(turb_vals) if turb_vals else 0.0
    run_dir = d / f"analysis-{time.strftime('%Y%m%d-%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    days_arg = int(math.ceil(span_days)) + 1
    gate = {key: _missing(need, have) for key, _, need in ANALYSES}
    status: dict[str, dict[str, dict]] = {key: {} for key, _, _ in ANALYSES}
    out_trains, findings, models = [], [], {}
    with _LOCK:
        for n, lb in enumerate(trains):
            hours = per_train_hours[lb]
            if not hours:
                continue
            db = run_dir / f"historian_{n + 1}.db"
            _build_db(db, lb, hours, turb_fill, meta["filename"])
            con = historian.open_ro(db)
            try:
                tr = {"label": lb, "db": db.name}
                run = [h for h in hours if h[1] == "RUN"]
                first = hours[0][0]
                run_ref = sum(1 for h in run if h[0] <= first + timedelta(days=analytics.REFERENCE_DAYS))
                run_days = len({h[0].date() for h in run})
                turb_days = len({h[0].date() for h in hours if h[2].get("turbidity") is not None})

                def mark(key, ok, reason=None):
                    status[key][lb] = {"ran": ok, "reason": None if ok else reason}

                # KPIs over the last 24 running hours, by analytics.kpis
                tr["kpis"] = _kpis(con, have, mapped) if run else {}
                for key in ("kpi_recovery", "kpi_rejection", "kpi_sec"):
                    if not gate[key]:
                        mark(key, bool(run), "אין שעות פעולה שלמות בקובץ")
                if "perm_flow" in have:
                    p = analytics.production_summary(con, days=days_arg)
                    tr["production"] = {"production_m3": p["production_m3"], "days": round(span_days, 1)}
                    if "power_kw" in have:
                        tr["production"].update(energy_kwh=p["energy_kwh"], sec_kwh_m3=p["sec_kwh_m3"])
                    if st_i is not None or lb in st_cols or None in st_cols:
                        tr["production"]["availability_pct"] = p["availability_pct"]
                # normalized permeate flow and the CIP forecast
                if not gate["npf"]:
                    if len(run) < 12:
                        mark("npf", False, f"צריך לפחות 12 שעות פעולה שלמות לקו בסיס; יש {len(run)}")
                    else:
                        s = analytics.npf_series(con, "A", days=days_arg)
                        tr["npf"] = {"points": s["points"], "cips": s["cips"]}
                        mark("npf", bool(s["points"]), "לא נוצרו נקודות: פחות מ-6 שעות פעולה ברצף")
                if not gate["forecast"]:
                    f = analytics.fouling_forecast(con, "A")
                    f["train"] = lb
                    tr["forecast"] = f
                    if f["status"] in ("ok", "no_trend"):
                        mark("forecast", True)
                    elif f["status"] == "cleaning":
                        mark("forecast", False, "הקו בניקוי CIP בסוף הקובץ")
                    else:
                        mark("forecast", False, f"צריך לפחות 72 שעות פעולה מאז הניקוי האחרון; יש {f.get('hours_running_since_cip', 0)}")
                # anomalies: pump efficiency, sensor drift, intake turbidity (one call, inert checks skipped)
                pump_ok = not gate["pump_efficiency"]
                if pump_ok and span_days < analytics.REFERENCE_DAYS + 3:
                    pump_ok = False
                    mark("pump_efficiency", False, f"צריך יותר מ-{analytics.REFERENCE_DAYS + 3} ימים: {analytics.REFERENCE_DAYS} ימי ייחוס למודל המשאבה ועוד 3 להשוואה. בקובץ {span_days:.1f}")
                elif pump_ok and run_ref < 100:
                    pump_ok = False
                    mark("pump_efficiency", False, f"צריך לפחות 100 שעות פעולה שלמות ב-{analytics.REFERENCE_DAYS} הימים הראשונים; יש {run_ref}")
                with _pump_cache(con, allow=pump_ok):
                    if pump_ok:
                        m = analytics.pump_model(con, "A")
                        models[lb] = {"fit_rmse_pct": m["fit_rmse_pct"], "reference_until": m["reference_until"]} if m else None
                        mark("pump_efficiency", bool(m), "מודל המשאבה לא נלמד")
                    an = analytics.anomalies(con, days=days_arg)
                kinds_ok = {"pump_efficiency": pump_ok, "sensor_drift": not gate["sensor_drift"] and run_days >= 2,
                            "intake_event": not gate["intake_event"] and turb_days > 10}
                if not gate["sensor_drift"]:
                    mark("sensor_drift", kinds_ok["sensor_drift"], f"צריך לפחות 2 ימי פעולה; יש {run_days}")
                if not gate["intake_event"]:
                    mark("intake_event", kinds_ok["intake_event"], f"צריך יותר מ-10 ימים עם עכירות; יש {turb_days}")
                for x in an["findings"]:
                    if not kinds_ok.get(x["kind"]):
                        continue  # a neutralised check cannot find anything; this guard keeps it that way
                    x = dict(x, train="*" if x["train"] == "*" else lb)
                    if x["train"] == "*" and any(y["kind"] == x["kind"] and y["since"] == x["since"] for y in findings):
                        continue
                    findings.append(x)
                # pump condition signals versus the start of the file
                if not gate["pump_telemetry"]:
                    pt = analytics.pump_telemetry(con, "A", days=min(30, days_arg))
                    pt.update(train=lb, tag=None, baseline_overlaps=span_days < analytics.REFERENCE_DAYS + 1)
                    keep = {"sec", "power", "pressure" if "feed_pressure" in have else "", "flow" if "feed_flow" in have else "",
                            "vib" if "vib_mm_s" in mapped else "", "bearing" if "bearing_temp_c" in mapped else ""}
                    pt["now"] = {k: v for k, v in pt["now"].items() if k in keep}
                    pt["series"] = {k: v for k, v in pt["series"].items() if k in keep}
                    if "vib" not in keep:
                        pt["vib_zone"] = None
                    tr["pump"] = pt
                    mark("pump_telemetry", bool(run), "אין שעות פעולה שלמות")
            finally:
                con.close()
            out_trains.append(tr)

    analyses = []
    for key, title, need in ANALYSES:
        per = status[key]
        ran = [lb for lb, s in per.items() if s["ran"]]
        st = "not_run" if gate[key] or not ran else "ran" if len(ran) == len(trains) else "partial"
        analyses.append({"key": key, "title": title, "status": st, "missing": gate[key],
                         "reasons": [{"train": lb, "reason": s["reason"]} for lb, s in per.items() if not s["ran"] and s["reason"]],
                         "trains": ran})
    if any(a["key"] == "pump_efficiency" and a["status"] != "not_run" for a in analyses):
        assumptions.append(f"מודל המשאבה נלמד מ-{analytics.REFERENCE_DAYS} הימים הראשונים בקובץ, בהנחה שהמשאבה הייתה תקינה בהם")
    if any(t.get("pump", {}).get("baseline_overlaps") for t in out_trains):
        assumptions.append("קו הבסיס של אותות המשאבה חופף לתקופה הנבדקת, כי הקובץ קצר מ-22 ימים")
    if any(t.get("forecast") for t in out_trains):
        assumptions.append("סיפי הניקוי הם של המתקן המדומה (OM-3.1): ספיקה מתוקנת -10%, הפרש לחצים +15%, מעבר מלחים +10%")

    n_rows = len(tbl.rows)
    quality = {
        "file": meta["filename"], "encoding": tbl.encoding, "delimiter": tbl.delimiter.replace("\t", "TAB"),
        "decimal_comma": tbl.decimal_comma, "layout": tbl.layout, "ts_kind": TS_KINDS.get(ts_kind, ts_kind),
        "ts_parsed_pct": round(100 * ts_share, 1), "rows_in_file": n_rows, "rows_used": n_rows - bad_ts,
        "bad_timestamps": bad_ts, "bad_timestamp_examples": bad_examples, "malformed_lines": tbl.malformed,
        "skipped_top_lines": tbl.skipped_top, "from": _ts(t0), "to": _ts(t1), "span_days": round(span_days, 2),
        "interval_min": round(interval, 1) if interval else None, "resampled_hourly": bool(interval and interval < 59),
        "duplicates": duplicates, "unsorted_steps": unsorted, "status_source": "column" if has_status else "inferred",
        "missing": [{"column": name, "field": f, "he": FIELDS[f][0], "pct": round(100 * miss[name][0] / (n_rows or 1), 1),
                     "not_numeric": miss[name][1]} for _, f, _, _, _, name in cols],
        "trains": q_trains, "notes": notes,
    }
    rep = {"id": upload_id, "analysed_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "by": user.get("name"),
           "filename": meta["filename"], "sample": meta.get("sample"), "mapping": mapping, "quality": quality,
           "trains": out_trains, "anomalies": findings, "pump_models": models, "analyses": analyses,
           "assumptions": assumptions, "folder": run_dir.name,
           "method": "analytics.py של המתקן המדומה, על Historian זמני בסכמה שלו. קוד בלבד, בלי מודל שפה.",
           "note": "ממצאים מבוססי כללים. כל ממצא דורש אימות של איש תפעול לפני פעולה."}
    (d / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    return rep


# ---------------------------------------------------------------- the shipped sample files
def write_samples(out_dir: Path | None = None) -> list[Path]:
    """Regenerate data/samples from the simulator (30 days, hourly, offline sea data from the cache).
    The planted faults are moved earlier so all three fall inside 30 days: intake event day 12, pump
    wear from day 16, sensor drift from day 22. Train B starts fouled, so it is cleaned once in the file."""
    import random

    from . import simulator
    from .sea import Sea

    out_dir = out_dir or samples_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    saved = (simulator.INTAKE_EVENT_DAY, simulator.PUMP_FAULT_DAY, simulator.DRIFT_DAY)
    simulator.INTAKE_EVENT_DAY, simulator.PUMP_FAULT_DAY, simulator.DRIFT_DAY = 12, 16, 22
    try:
        con = sqlite3.connect(":memory:")
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA)
        start = datetime(2026, 10, 1, 0)
        sim = simulator.Simulator(con, Sea.load(offline=True), start, seed=11)
        sim.states["B"].fouling = 0.085
        sim.run_until(start + timedelta(days=30, hours=-1))
        rs = historian.rows(con, "SELECT * FROM readings ORDER BY ts, train")
    finally:
        simulator.INTAKE_EVENT_DAY, simulator.PUMP_FAULT_DAY, simulator.DRIFT_DAY = saved
    status = {"RUN": "RUN", "CIP": "CIP"}
    clean = out_dir / SAMPLES["clean"]
    with clean.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, lineterminator="\n")
        w.writerow(TEMPLATE_HEADER)
        for r in rs:
            w.writerow([r["ts"].replace("T", " "), r["train"], status[r["status"]], r["feed_pressure"], r["dp"], r["feed_flow"],
                        r["perm_flow"], r["feed_cond"], r["perm_cond_1"], r["perm_cond_2"], r["feed_temp"], r["turbidity"],
                        r["power_kw"], r["vib_mm_s"], r["bearing_temp_c"]])
    # the messy one: Hebrew headers in cp1255, semicolons, decimal commas, dd/mm/yyyy, an export line on top,
    # gaps, empty cells, a duplicated hour, a block out of order, mS/cm feed conductivity, no power and no turbidity
    rnd = random.Random(5)
    he_status = {"RUN": "בפעולה", "CIP": "ניקוי CIP"}
    lines = []
    for k, r in enumerate(rs):
        ts = datetime.fromisoformat(r["ts"])
        if datetime(2026, 10, 9, 3) <= ts < datetime(2026, 10, 9, 15):
            continue  # 12 hours missing from the export
        if r["train"] == "A" and datetime(2026, 10, 19, 20) <= ts < datetime(2026, 10, 20, 2):
            continue  # 6 more hours on train A only
        vals = [r["feed_pressure"], r["dp"], r["feed_flow"], r["perm_flow"], r["feed_cond"] / 1000.0, r["perm_cond_1"],
                r["perm_cond_2"], r["feed_temp"]]
        cells = ["" if (v is not None and rnd.random() < 0.004) else f"{v:.3f}".rstrip("0").rstrip(".").replace(".", ",") for v in vals]
        lines.append(";".join([ts.strftime("%d/%m/%Y %H:%M"), "קו " + {"A": "1", "B": "2"}[r["train"]], he_status[r["status"]]] + cells))
        if k == 300:
            lines.append(lines[-1])  # the same row exported twice
    block = lines[900:930]
    lines[900:930] = block[15:] + block[:15]  # half an day out of order
    header = "תאריך ושעה;קו;מצב;לחץ הזנה (bar);הפרש לחצים (bar);ספיקת הזנה (m3/h);ספיקת תוצר (m3/h);מוליכות הזנה (mS/cm);" \
             "מוליכות תוצר (uS/cm);מוליכות תוצר 2 (uS/cm);טמפרטורת הזנה (C)"
    messy = out_dir / SAMPLES["messy"]
    messy.write_bytes(("ייצוא Historian, מתקן מדומה (נתוני דוגמה), 30 ימים\r\n" + header + "\r\n" + "\r\n".join(lines) + "\r\n")
                      .encode("cp1255"))
    return [clean, messy]
