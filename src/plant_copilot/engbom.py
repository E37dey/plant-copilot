"""From a drawing to a bill of materials, a priced quote draft and a tender check. Code only, no model.

Reads a DXF with ezdxf (never executes anything from the file: no XREFs, images, OLE or scripts are
followed), turns block references and pipe lines into a BOM, checks it, prices it against a synthetic
catalogue, checks it against a synthetic tender, and draws the drawing as inline SVG.

What this reads, and nothing else (the samples in data/drawings follow it; make_samples.py writes them):

Blocks (INSERT). The block name says what the item is (BLOCKS below): EQ-TANK, EQ-PUMP-MD, EQ-PUMP,
  EQ-RO-PV, EQ-PD, EQ-CALCOL, VLV-BALL, VLV-BFLY, VLV-CHECK, VLV-PRV/PSV, VLV-BPV, STR-Y, SP-SAMPLE, INJ-QUILL,
  INST-PT/PI/FT/LT/LS/PDT/CIT, FIT-TEE/ELBOW/RED/FLANGE. A name with a known prefix (EQ-, VLV-, STR-, SP-,
  INJ-, INST-, FIT-) and an unknown rest is counted as a generic item of that family. Any other block is
  opened (up to MAX_DEPTH levels), so a skid block that holds valves is counted; if nothing inside is
  recognised it is listed as an unknown block and left out of the BOM.
Attributes on a block (case does not matter, aliases in ATTR_ALIASES): TAG, SIZE (DN50, DN150x50 for a
  reducing fitting, 6in, 8in for a vessel, 2000 L), PN (PN16, CL600, 1200 psi, ATM), MAT, SERVICE (HP, CONC,
  LP, PERM, CHEM), DESC, DUTY (DUTY or STANDBY, pumps), LOC (where an instrument sits, e.g. "P-201A DISCH").
  Inch sizes of pipe, valves, fittings and instruments become DN (6in = DN150); a vessel keeps its inch size.
  ASME classes (CL150/300/600/900/1500/2500) are kept as written and given a nominal PN (20/50/110/150/260/420)
  only to compare rating levels against the tender. That is not a flange compatibility check.
Pipes: LINE, LWPOLYLINE, POLYLINE and ARC on a layer PIPE-<SERVICE>-DN<size>-<MATERIAL>-<PN or CL rating>,
  e.g. PIPE-HP-DN150-SDSS-CL600 (parts in any order). Length is the geometry, arcs and polyline bulges by their
  arc length, converted to metres from $INSUNITS (0 = not set: millimetres assumed, and the screen says so).
  A drawing whose title block scale is NTS, or not a number ("AS NOTED"), gives no pipe lengths: they are
  listed, not priced. A missing scale is a warning; lengths are still taken from the geometry.
Title block: a block TITLEBLOCK (DWG_NO, REV, TITLE, SCALE, DATE, DRAWN, CHECKED, SHEET) in model space or a
  paper space layout. REVROW blocks (REV, DATE, DESC) are the revision table.

Hostile files: the record count is checked on the raw bytes before parsing, the work of opening every block
(MINSERT rows x columns included) is counted before anything is expanded, every coordinate must be finite and
plausible, every text value is cut to MAX_TEXT characters, a drawing with more than MAX_BOM_LINES distinct BOM
lines is refused before the checks run, highlight lists are cut to MAX_HL handles, and the whole analysis must be
valid JSON under MAX_RESPONSE bytes before a file is kept. Every refusal comes with a Hebrew reason.
"""

from __future__ import annotations

import csv
import hashlib
import html
import io
import json
import math
import re
import secrets
import shutil
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

from . import config

MAX_BYTES = 6 * 1024 * 1024      # the same limit web.py enforces before the body is read
MAX_RECORDS = 15_000             # records (group code 0) in the file, counted on the bytes before parsing (parse is
                                 # about 60 microseconds a record, so the largest accepted file parses in about 1 s)
MAX_ENTITIES = 40_000            # entities visited once every block is opened, for the BOM and again for the picture
NESTED_COST = 4                  # an entity reached through a block costs ezdxf a copy and a transform, twice (BOM and
                                 # picture): measured about 4x a top-level one, so it counts 4 against MAX_ENTITIES
MAX_DEPTH = 4                   # how deep blocks are opened, the same for the BOM and the picture
MAX_PRIMS = 12_000               # SVG primitives; past this the picture is cut and says so
MAX_BOM_LINES = 500              # distinct BOM lines; past this the file is refused before the checks run
MAX_TEXT = 120                   # characters kept from any text in the file (attribute, layer, block name, text)
MAX_RESPONSE = 3_000_000         # bytes of JSON for one analysis
MAX_SECONDS = 3.0                # one analysis; past this the file is refused, never left running
COORD_LIMIT = 1e9                # drawing units; a coordinate past this (or NaN, inf) is not a drawing
MAX_PIPE_M = 10_000.0            # metres of pipe in one drawing, and in one segment
ID_RE = re.compile(r"^\d{8}-\d{6}-[0-9a-f]{6}$")
SAMPLES = {  # key -> (file in data/drawings, Hebrew label)
    "dosing": ("chem_dosing_skid_rev_B.dxf", "סקיד מינון SBS, Rev B"),
    "ro": ("ro_rack_section_rev_0.dxf", "מקבץ Pressure vessels של RO, Rev 0"),
    "dosing_a": ("chem_dosing_skid_rev_A.dxf", "סקיד מינון SBS, Rev A (גרסה קודמת)"),
}
READS = ("המסך קורא קובצי DXF עם בלוקים ותכונות (attributes), בקוד ובלי מודל שפה. שרטוט סרוק (PDF או תמונה) נקרא "
         "במודל ראייה רק בחלק 'קריאת השרטוט ב-AI מול ה-DXF', ב'שרטוט משלך', כרשימה שאדם בודק, ולא נכנס לכתב הכמויות או למחיר.")
LENGTH_NOTE = ("אורך צנרת = סכום הקווים בשכבות PIPE, בדו-ממד. עליות אנכיות שלא שורטטו וגוף המגופים לא נכללים. "
               "לכתב כמויות לביצוע לוקחים אורכים מאיזומטריה.")

# ---------------------------------------------------------------- vocabulary
FAMILY_ORDER = {"equipment": 0, "valve": 1, "instrument": 2, "fitting": 3, "pipe": 4}
FAMILY_HE = {"equipment": "ציוד", "valve": "מגופים ואביזרי קו", "instrument": "מכשור", "fitting": "אביזרי צנרת", "pipe": "צנרת"}
BLOCKS = {  # block name -> (type, family, Hebrew)
    "EQ-TANK": ("tank", "equipment", "מיכל"),
    "EQ-PUMP-MD": ("metering_pump", "equipment", "משאבת מינון"),
    "EQ-PUMP": ("pump", "equipment", "משאבה"),
    "EQ-RO-PV": ("ro_vessel", "equipment", "Pressure vessel ל-RO"),
    "VLV-BALL": ("ball_valve", "valve", "מגוף כדורי"),
    "VLV-BFLY": ("butterfly_valve", "valve", "מגוף פרפר"),
    "VLV-CHECK": ("check_valve", "valve", "שסתום אל-חוזר"),
    "EQ-PD": ("pulsation_dampener", "equipment", "מנחת פעימות"),
    "EQ-CALCOL": ("calibration_column", "equipment", "עמוד כיול"),
    "VLV-PRV": ("relief_valve", "valve", "שסתום ביטחון"),
    "VLV-PSV": ("relief_valve", "valve", "שסתום ביטחון"),
    "VLV-BPV": ("back_pressure_valve", "valve", "שסתום לחץ נגדי"),
    "STR-Y": ("y_strainer", "valve", "מסנן Y"),
    "SP-SAMPLE": ("sample_valve", "valve", "ברז דיגום"),
    "INJ-QUILL": ("injection_quill", "valve", "מזרק כימיקל (quill)"),
    "INST-PT": ("pressure_transmitter", "instrument", "משדר לחץ"),
    "INST-PI": ("pressure_gauge", "instrument", "מד לחץ"),
    "INST-FT": ("flow_transmitter", "instrument", "מד ספיקה"),
    "INST-LT": ("level_transmitter", "instrument", "משדר מפלס"),
    "INST-LS": ("level_switch", "instrument", "מפסק מפלס"),
    "INST-PDT": ("dp_transmitter", "instrument", "משדר הפרש לחצים"),
    "INST-CIT": ("conductivity_analyzer", "instrument", "מנתח מוליכות"),
    "FIT-TEE": ("tee", "fitting", "מסעף T"),
    "FIT-ELBOW": ("elbow", "fitting", "קשת 90°"),
    "FIT-RED": ("reducer", "fitting", "מעבר קוטר"),
    "FIT-FLANGE": ("flange", "fitting", "אוגן"),
}
TYPE_ORDER = {v[0]: i for i, v in enumerate(BLOCKS.values())}
PREFIX = {"EQ-": ("equipment", "ציוד"), "VLV-": ("valve", "מגוף"), "STR-": ("valve", "מסנן"), "SP-": ("valve", "נקודת דיגום"),
          "INJ-": ("valve", "מזרק"), "INST-": ("instrument", "מכשיר"), "FIT-": ("fitting", "אביזר צנרת")}
TITLE_BLOCK, REV_ROW = "TITLEBLOCK", "REVROW"
ATTR_ALIASES = {"TAG": ("TAG", "TAGNO", "TAG_NO", "ITEM"), "SIZE": ("SIZE", "DN", "NPS"), "PN": ("PN", "RATING", "CLASS", "PRESSURE"),
                "MAT": ("MAT", "MATERIAL"), "SERVICE": ("SERVICE", "FLUID", "LINE_SERVICE"), "DESC": ("DESC", "DESCRIPTION"),
                "DUTY": ("DUTY", "MODE"), "LOC": ("LOC", "LOCATION", "AT")}
REQUIRED = {"equipment": ("TAG", "SIZE", "PN", "MAT"), "valve": ("TAG", "SIZE", "PN", "MAT"),
            "instrument": ("TAG", "SIZE", "PN", "MAT"), "fitting": ("SIZE", "PN", "MAT")}
SERVICES = {"HP": "מי ים בלחץ גבוה", "CONC": "תרכיז", "LP": "מי ים בלחץ נמוך", "PERM": "פרמיאט", "CHEM": "כימיקל"}
MATERIALS = {  # alias (upper, no spaces) -> code
    "PVCU": "PVC-U", "PVC-U": "PVC-U", "UPVC": "PVC-U", "PVC": "PVC-U", "PE": "PE100", "HDPE": "PE100", "PE100": "PE100",
    "PVDF": "PVDF", "SDSS": "SDSS", "2507": "SDSS", "S32750": "SDSS", "SUPERDUPLEX": "SDSS", "DSS": "DSS", "2205": "DSS",
    "S32205": "DSS", "S31803": "DSS", "DUPLEX": "DSS", "6MO": "6MO", "254SMO": "6MO", "S31254": "6MO",
    "SS316L": "SS316L", "316L": "SS316L", "SS316": "SS316L", "316": "SS316L", "SS304": "SS304", "304": "SS304",
    "304L": "SS304", "CS": "CS", "A106": "CS", "CARBONSTEEL": "CS", "FRP": "FRP", "GRP": "FRP",
}
MATERIAL_NAME = {"PVC-U": "PVC-U", "PE100": "PE100 (HDPE)", "PVDF": "PVDF", "SDSS": "Super duplex S32750", "DSS": "Duplex S32205",
                 "6MO": "6Mo S31254", "SS316L": "SS 316L", "SS304": "SS 304", "CS": "פלדת פחמן", "FRP": "FRP/GRP"}
INCH_DN = {"1/4": 8, "3/8": 10, "1/2": 15, "3/4": 20, "1": 25, "1-1/4": 32, "1.25": 32, "1-1/2": 40, "1.5": 40, "2": 50,
           "2-1/2": 65, "2.5": 65, "3": 80, "4": 100, "5": 125, "6": 150, "8": 200, "10": 250, "12": 300}
CLASS_PN = {150: 20, 300: 50, 600: 110, 900: 150, 1500: 260, 2500: 420}  # ASME class -> nominal PN (ISO 7005 naming)
UNITS = {1: ("inch", 0.0254), 2: ("feet", 0.3048), 4: ("mm", 0.001), 5: ("cm", 0.01), 6: ("m", 1.0)}
RATING_NOTE = ("דירוגי לחץ מושווים לפי הכינוי הנומינלי: PN כמו שהוא, CL לפי ה-PN המקביל (CL150=PN20, CL300=PN50, "
               "CL600=PN110). זו לא בדיקת התאמה בין אוגנים: אוגן PN ואוגן CL לא מתחברים זה לזה.")
STATUS_HE = {"ok": "תקין", "fail": "נכשל", "warn": "לבדיקה", "skip": "לא רץ"}
TENDER_HE = {"met": "עומד", "not_met": "לא עומד", "unknown": "לא ניתן לקבוע מהשרטוט"}
ROOT_DATA = lambda: config.ROOT / "data"  # noqa: E731
_LOCK = threading.Lock()
_CACHE: dict = {}  # id -> (stamp, analysis)


def _ezdxf():
    try:
        import ezdxf  # noqa: F401
        from ezdxf import recover  # noqa: F401
    except ImportError as e:  # the dependency is in pyproject.toml; say what is missing instead of a 500
        raise RuntimeError("ezdxf לא מותקן בשרת (pip install ezdxf)") from e
    import ezdxf

    return ezdxf


# ---------------------------------------------------------------- normalising what the drawing says
def norm_material(s: str) -> str:
    t = re.sub(r"[\s_]", "", (s or "").upper())
    return MATERIALS.get(t) or MATERIALS.get(t.replace("-", "")) or t


def cut(s, n: int = MAX_TEXT) -> str:
    """Every text taken from the file is cut here, so a 500,000-character attribute costs nothing downstream."""
    s = "" if s is None else str(s)
    return s if len(s) <= n else s[:n] + "…"


def norm_size(s: str, to_dn: bool = True) -> tuple[str, list[int]]:
    """'DN 25' -> ('DN25', [25]); 'DN150x50' -> ('DN150x50', [150, 50]); '6in' -> ('DN150', [150]);
    '8in' with to_dn=False (a vessel) -> ('8in', [200]); '2000 L' -> ('2000L', []). A DN of more than five
    digits is not a size: it is kept as written, with no DN."""
    t = re.sub(r"\s", "", (s or "").upper()).replace("×", "X")[:40]
    if not t:
        return "", []
    m = re.fullmatch(r"(?:DN)?(\d{1,5})(?:X(?:DN)?(\d{1,5}))?", t)
    if m:
        a, b = int(m.group(1)), m.group(2)
        return (f"DN{a}x{int(b)}", [a, int(b)]) if b else (f"DN{a}", [a])
    m = re.fullmatch(r'([\d./-]{1,8})(?:IN|INCH|"|\'\')(?:X([\d./-]{1,8})(?:IN|INCH|"|\'\')?)?', t)
    if m:
        a, b = INCH_DN.get(m.group(1)), INCH_DN.get(m.group(2)) if m.group(2) else None
        if not to_dn or not a or (m.group(2) and not b):
            return (f"{m.group(1)}in" + (f"x{m.group(2)}in" if m.group(2) else "")), [x for x in (a, b) if x]
        return (f"DN{a}x{b}", [a, b]) if b else (f"DN{a}", [a])
    return t, []


def norm_rating(s: str) -> tuple[str, float | None]:
    """'PN 16' -> ('PN16', 16.0); '1200 psi' -> ('1200 psi', 82.7); 'ATM' -> ('ATM', 0.0);
    'CL600' -> ('CL600', 110.0), the nominal PN of the class, used only to compare rating levels."""
    t = re.sub(r"\s", "", (s or "").upper())[:40]
    if not t:
        return "", None
    num = r"(\d{1,4}(?:\.\d{1,3})?)"
    if m := re.fullmatch(rf"PN{num}", t):
        return f"PN{float(m.group(1)):g}", float(m.group(1))
    if m := re.fullmatch(rf"{num}BARG?", t):
        return f"{float(m.group(1)):g} bar", float(m.group(1))
    if m := re.fullmatch(rf"{num}PSIG?", t):
        return f"{float(m.group(1)):g} psi", round(float(m.group(1)) * 0.0689476, 1)
    if t in ("ATM", "ATMOSPHERIC"):
        return "ATM", 0.0
    if m := re.fullmatch(r"(?:CL|CLASS|#)(\d{3,4})|(\d{3,4})#", t):
        c = int(m.group(1) or m.group(2))
        return f"CL{c}", (float(CLASS_PN[c]) if c in CLASS_PN else None)
    return t, None


def parse_pipe_layer(layer: str) -> dict | None:
    up = (layer or "").upper()
    if not re.match(r"^PIPE([-_ ]|$)", up):
        return None
    out = {"service": "", "size": "", "dns": [], "rating": "", "bar": None, "material": "", "other": []}
    for tok in [x for x in re.split(r"[-_ ]+", up)[1:] if x][:12]:
        if tok in SERVICES:
            out["service"] = tok
        elif re.fullmatch(r"DN\d{1,5}|[\d.]{1,4}IN", tok):
            out["size"], out["dns"] = norm_size(tok)
        elif re.fullmatch(r"PN\d{1,4}(\.\d{1,3})?|(CL|CLASS)\d{3,4}", tok):
            out["rating"], out["bar"] = norm_rating(tok)
        elif norm_material(tok) in MATERIAL_NAME:
            out["material"] = norm_material(tok)
        elif tok != "U":  # the U of a split PVC-U
            out["other"].append(tok)
    return out


def classify(block: str) -> tuple[str, str, str] | None:
    b = (block or "").upper()
    if b in BLOCKS:
        return BLOCKS[b]
    for p, (fam, he) in PREFIX.items():
        if b.startswith(p):
            return f"{fam}_other", fam, f"{he} (בלוק {b})"
    return None


def rev_key(rev: str) -> tuple:
    """Letters (A, B, ... Z, AA: before issue) come before digits (0, 1, 2: issued). Letters by length, then
    alphabet, so AA comes after Z."""
    r = (rev or "").strip().upper()[:12]
    if r.isdigit():
        return (1, int(r), 0, "")
    return (0, 0, len(r), r)


def _attrs(ins) -> dict:
    raw = {}
    for a in (getattr(ins, "attribs", []) or [])[:64]:
        try:
            raw[cut(a.dxf.tag, 40).upper()] = cut((a.dxf.text or "").strip())
        except Exception:
            continue
    try:  # constant attribute definitions live in the block, not on the reference
        for ad in ins.doc.blocks.get(ins.dxf.name).query("ATTDEF"):
            if ad.is_const:
                raw.setdefault(cut(ad.dxf.tag, 40).upper(), cut((ad.dxf.text or "").strip()))
    except Exception:
        pass
    out = {}
    for key, names in ATTR_ALIASES.items():
        for n in names:
            if raw.get(n):
                out[key] = raw[n]
                break
        else:
            out[key] = ""
    out["_raw"] = raw
    return out


# ---------------------------------------------------------------- reading the file
def check_bytes(data: bytes, filename: str) -> None:
    """Refuse what is not a DXF, with the reason, before ezdxf sees it."""
    name = (filename or "").lower()
    if name.endswith(".dwg"):
        raise ValueError("קובץ DWG לא נקרא כאן. שמור אותו כ-DXF בתוכנת ה-CAD ונסה שוב")
    if name.endswith(".pdf"):
        raise ValueError("כתב כמויות נבנה רק מ-DXF. שרטוט סרוק או PDF נקרא במודל ראייה בחלק 'קריאת השרטוט ב-AI מול ה-DXF', ב'שרטוט משלך', כרשימה שאדם בודק")
    if not name.endswith(".dxf"):
        raise ValueError("רק קובץ DXF (סיומת .dxf)")
    if len(data) > MAX_BYTES:
        raise ValueError(f"הקובץ גדול מ-{MAX_BYTES // (1024 * 1024)}MB")
    if not data.strip():
        raise ValueError("הקובץ ריק")
    head = data[:64]
    if head.startswith(b"%PDF"):
        raise ValueError("זה PDF בסיומת .dxf. PDF נקרא במודל ראייה בחלק 'קריאת השרטוט ב-AI מול ה-DXF', ב'שרטוט משלך', לא כאן")
    if head.startswith(b"AC10"):
        raise ValueError("זה קובץ DWG בסיומת .dxf. שמור אותו כ-DXF בתוכנת ה-CAD")
    if head.startswith(b"AutoCAD Binary DXF"):
        raise ValueError("DXF בינארי לא נתמך. שמור את השרטוט כ-ASCII DXF ונסה שוב")
    if head.startswith((b"PK\x03\x04", b"\x89PNG", b"\xff\xd8", b"MZ")) or b"\x00" in data[:4096]:
        raise ValueError("זה לא קובץ DXF")
    first = data.lstrip()[:20].split(b"\n")[0].strip()
    if first not in (b"0", b"999"):
        raise ValueError("זה לא נראה כמו קובץ DXF (DXF מתחיל בקוד 0 או 999)")
    n = count_records(data)
    if n > MAX_RECORDS:
        raise ValueError(f"השרטוט גדול מדי לניתוח בהדגמה: {n:,} רשומות בקובץ, עד {MAX_RECORDS:,}")


def count_records(data: bytes) -> int:
    """Records (group code 0) in an ASCII DXF, from the bytes: code lines are every other line. A few
    milliseconds for 6 MB, so a file of 240,000 points is refused before ezdxf spends seconds on it."""
    lines = data.lstrip().split(b"\n")
    return sum(1 for c in lines[0::2] if c.strip() == b"0")


def read_doc(data: bytes):
    """Parse with ezdxf's recover mode (tolerant of small structure errors). Any failure is a ValueError
    with a Hebrew reason, never the parser's own text."""
    _ezdxf()
    from ezdxf import recover

    # the cheap refusals again, for every caller (a stored file, a test), before ezdxf spends seconds
    if data[:64].lstrip().startswith(b"AutoCAD Binary DXF"):
        raise ValueError("DXF בינארי לא נתמך. שמור את השרטוט כ-ASCII DXF ונסה שוב")
    if len(data) > MAX_BYTES:
        raise ValueError(f"הקובץ גדול מ-{MAX_BYTES // (1024 * 1024)}MB")
    n = count_records(data)
    if n > MAX_RECORDS:
        raise ValueError(f"השרטוט גדול מדי לניתוח בהדגמה: {n:,} רשומות בקובץ, עד {MAX_RECORDS:,}")
    try:
        doc, _auditor = recover.read(io.BytesIO(data))
    except Exception as e:  # DXFStructureError, UnicodeDecodeError, anything: a clear 400, never a 500
        raise ValueError("הקובץ לא נקרא כ-DXF: המבנה שלו שבור או לא נתמך. שמור אותו מחדש כ-ASCII DXF") from e
    n = len(doc.modelspace())
    if n > MAX_RECORDS:
        raise ValueError(f"השרטוט גדול מדי לניתוח בהדגמה ({n:,} ישויות)")
    if n == 0 and not any(len(lay) for lay in doc.layouts if lay.name != "Model"):
        raise ValueError("השרטוט ריק: אין בו ישויות")
    return doc


BAD_COORD = ("בשרטוט יש קואורדינטה או מידה לא סבירה (NaN, אינסוף, או יותר ממיליארד יחידות). "
             "בדוק את היחידות ($INSUNITS) ואת הקובץ ב-CAD")


def _ok(*vals) -> bool:
    try:
        return all(math.isfinite(v) and abs(v) <= COORD_LIMIT for v in vals)
    except TypeError:
        return False


def check_coords(e) -> None:
    """A coordinate, radius, height or scale that is NaN, infinite or absurd: the file is refused, so nothing
    downstream (lengths, the picture, the JSON) ever sees it."""
    d = e.dxf
    for a in ("insert", "start", "end", "center", "location"):
        if d.hasattr(a):
            v = d.get(a)
            if not _ok(v.x, v.y, v.z):
                raise ValueError(BAD_COORD)
    for a in ("radius", "height", "char_height", "xscale", "yscale", "zscale", "rotation", "row_spacing", "column_spacing",
              "start_angle", "end_angle", "bulge"):
        if d.hasattr(a) and not _ok(d.get(a)):
            raise ValueError(BAD_COORD)
    if e.dxftype() == "LWPOLYLINE":
        if not all(_ok(x, y, b) for x, y, b in e.get_points("xyb")):
            raise ValueError(BAD_COORD)


def _mcount(e) -> int:
    """Instances of one INSERT: rows x columns for a MINSERT, else 1. Read from the attributes, nothing expanded."""
    try:
        r, c = int(e.dxf.get("row_count", 1) or 1), int(e.dxf.get("column_count", 1) or 1)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(BAD_COORD)
    return max(1, r) * max(1, c)


def expanded_size(doc, limit: int = MAX_ENTITIES) -> int:
    """How many entities opening every block (to MAX_DEPTH, MINSERT rows x columns included) would visit,
    counted from the block definitions without expanding anything. An entity inside a block counts
    NESTED_COST (it is copied and transformed to be read). Stops counting past the limit."""
    memo: dict = {}

    def block(name: str, depth: int) -> int:  # cost of the contents of a block inserted at this depth
        if depth >= MAX_DEPTH:
            return 0
        key = (name, depth)
        if key not in memo:
            memo[key] = limit + 1  # a block that contains itself counts as too big while it is being counted
            blk = doc.blocks.get(name)
            total = 0
            for x in (blk or []):
                if x.dxftype() == "ATTDEF":  # never expanded: ezdxf skips attribute definitions in virtual_entities
                    continue
                total += one(x, depth + 1)
                if total > limit:
                    break
            memo[key] = total
        return memo[key]

    def one(e, depth: int) -> int:
        w = 1 if depth == 0 else NESTED_COST
        t = e.dxftype()
        if t == "INSERT":
            inner = w * (1 + len(e.attribs)) + block(e.dxf.name, depth)
            return min(_mcount(e) * inner, limit + 1)
        if t == "DIMENSION" and e.dxf.hasattr("geometry"):
            return w + block(e.dxf.geometry, depth)
        return w

    total = 0
    for e in doc.modelspace():
        total += one(e, 0)
        if total > limit:
            return total
    return total


class _Clock:
    """One time ceiling for an analysis: past it the file is refused, never left running."""

    def __init__(self, seconds: float = MAX_SECONDS):
        self.end = time.monotonic() + seconds

    def check(self) -> None:
        if time.monotonic() > self.end:
            raise ValueError(f"ניתוח השרטוט ארך יותר מ-{MAX_SECONDS:g} שניות ונעצר. השרטוט מורכב מדי להדגמה")


def _seg_len(p1, p2, bulge: float) -> float:
    c = math.dist((p1[0], p1[1]), (p2[0], p2[1]))
    if not bulge or c == 0:
        return c
    th = 4 * math.atan(abs(bulge))
    return c / (2 * math.sin(th / 2)) * th


def entity_length(e) -> float | None:
    """Length in drawing units of a LINE, ARC, LWPOLYLINE or POLYLINE (bulges as arcs). None for anything else."""
    t = e.dxftype()
    if t == "LINE":
        return math.dist(tuple(e.dxf.start), tuple(e.dxf.end))
    if t == "ARC":
        span = (e.dxf.end_angle - e.dxf.start_angle) % 360 or 360.0
        return e.dxf.radius * math.radians(span)
    if t == "LWPOLYLINE":
        pts = list(e.get_points("xyb"))
        segs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if e.closed and len(pts) > 1 else [])
        return sum(_seg_len(a, b, a[2]) for a, b in segs)
    if t == "POLYLINE":
        if e.is_2d_polyline:
            pts = [(v.dxf.location.x, v.dxf.location.y, v.dxf.bulge) for v in e.vertices]
            segs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if e.is_closed and len(pts) > 1 else [])
            return sum(_seg_len(a, b, a[2]) for a, b in segs)
        if e.is_3d_polyline:
            pts = [tuple(v.dxf.location) for v in e.vertices]
            return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))
    return None


class _Walk:
    """Everything the BOM needs from model space: items, pipe segments, title block, unknown blocks."""

    def __init__(self, doc, clock: _Clock | None = None):
        self.doc, self.items, self.pipes = doc, [], []
        self.clock = clock or _Clock()
        self.unknown: Counter = Counter()
        self.titles, self.revrows, self.seen = [], [], 0
        self.pipe_like_other: Counter = Counter()  # pipe geometry on a PIPE layer we could not measure
        for e in doc.modelspace():
            self.visit(e, e.dxf.handle, 0)
        if not self.titles:  # a title block in a paper space layout
            for lay in doc.layouts:
                if lay.name == "Model":
                    continue
                for e in list(lay.query("INSERT"))[:200]:
                    nm = cut(e.dxf.name).upper()
                    if nm == TITLE_BLOCK:
                        self.titles.append(_attrs(e)["_raw"])
                    elif nm == REV_ROW:
                        self.revrows.append(_attrs(e)["_raw"])

    def _count(self, n: int = 1):
        self.seen += n
        if self.seen > MAX_ENTITIES:
            raise ValueError(f"השרטוט גדול מדי לניתוח בהדגמה (יותר מ-{MAX_ENTITIES:,} ישויות אחרי פתיחת הבלוקים)")
        if self.seen % 500 == 0:
            self.clock.check()

    def visit(self, e, top: str, depth: int):
        self._count()
        check_coords(e)
        t = e.dxftype()
        if t == "INSERT":
            n = _mcount(e)
            if n > 1:  # a MINSERT: every instance is counted before one of them is made
                self._count(n - 1)
                for one in e.multi_insert():
                    check_coords(one)
                    self.insert(one, top, depth)
            else:
                self.insert(e, top, depth)
            return
        pl = parse_pipe_layer(cut(e.dxf.get("layer", "")))
        if pl is None:
            return
        ln = entity_length(e)
        if ln is None:
            if t not in ("TEXT", "MTEXT", "DIMENSION", "HATCH", "POINT"):
                self.pipe_like_other[t] += 1
            return
        if not math.isfinite(ln) or abs(ln) > COORD_LIMIT:
            raise ValueError(BAD_COORD)
        self.pipes.append({"hl": top, "layer": cut(e.dxf.layer), "units": ln, **pl})

    def insert(self, e, top: str, depth: int):
        name = cut(e.dxf.name).upper()
        if name == TITLE_BLOCK:
            self.titles.append(_attrs(e)["_raw"])
            return
        if name == REV_ROW:
            self.revrows.append(_attrs(e)["_raw"])
            return
        kind = classify(name)
        if kind:
            a = _attrs(e)
            typ, fam, he = kind
            size, dns = norm_size(a["SIZE"], to_dn=fam != "equipment")  # 6in valve = DN150; an 8in vessel stays 8in
            rating, bar = norm_rating(a["PN"])
            p = e.dxf.insert
            self.items.append({
                "tag": a["TAG"].upper(), "block": name, "type": typ, "family": fam, "type_he": he,
                "size": size, "size_label": size if (dns or not size) else a["SIZE"], "dns": dns, "rating": rating, "bar": bar, "material": norm_material(a["MAT"]),
                "service": a["SERVICE"].upper(), "desc": a["DESC"], "duty": a["DUTY"].upper(), "loc": a["LOC"].upper(),
                "hl": top, "x": round(p.x, 1), "y": round(p.y, 1),
                "missing": [k for k in REQUIRED[fam] if not a[k]],
            })
            return
        if depth >= MAX_DEPTH:
            self.unknown[name] += 1
            return
        before = len(self.items) + len(self.pipes) + len(self.titles)
        try:
            for v in e.virtual_entities():
                self.visit(v, top, depth + 1)
        except ValueError:
            raise
        except Exception:
            pass  # a block ezdxf cannot explode is listed as unknown below
        if len(self.items) + len(self.pipes) + len(self.titles) == before and not name.startswith("*"):
            self.unknown[name] += 1


# ---------------------------------------------------------------- the BOM
def _tag_key(t: str):
    return [int(x) if x.isdigit() else x for x in re.split(r"(\d+)", t or "")]


def build_bom(items: list[dict], pipes: list[dict], to_m: float) -> list[dict]:
    groups: dict = {}
    for it in items:
        k = (FAMILY_ORDER[it["family"]], it["type"], it["block"] if it["type"].endswith("_other") else "",
             it["size"], it["rating"], it["material"])
        g = groups.setdefault(k, {"family": it["family"], "type": it["type"], "type_he": it["type_he"], "size": it["size"],
                                  "size_label": it["size_label"], "dns": it["dns"], "rating": it["rating"], "bar": it["bar"], "material": it["material"],
                                  "unit": "pcs", "qty": 0, "tags": [], "hl": [], "services": set(), "descs": [], "layers": []})
        g["qty"] += 1
        if it["tag"]:
            g["tags"].append(it["tag"])
        g["hl"].append(it["hl"])
        if it["service"]:
            g["services"].add(it["service"])
        if it["desc"] and it["desc"] not in g["descs"]:
            g["descs"].append(it["desc"])
    for p in pipes:
        k = (FAMILY_ORDER["pipe"], "pipe", "", p["size"], p["rating"], p["material"])
        g = groups.setdefault(k, {"family": "pipe", "type": "pipe", "type_he": "צינור", "size": p["size"], "size_label": p["size"],
                                  "dns": p["dns"],
                                  "rating": p["rating"], "bar": p["bar"], "material": p["material"], "unit": "m", "qty": 0.0,
                                  "tags": [], "hl": [], "services": set(), "descs": [], "layers": [], "segments": 0, "qty_mm": 0.0,
                                  "by_service": {}})
        g["qty"] += p["units"] * to_m
        g["qty_mm"] += p["units"] * to_m * 1000
        g["segments"] += 1
        g["hl"].append(p["hl"])
        if p["service"]:
            g["services"].add(p["service"])
        g["layers"].append(p["layer"])
        # one spec is one BOM line (it is bought together); the tender judges each service on its own
        s = g["by_service"].setdefault(p["service"], {"m": 0.0, "layers": [], "hl": []})
        s["m"] += p["units"] * to_m
        s["layers"].append(p["layer"])
        s["hl"].append(p["hl"])  # duplicates dropped below, in one pass (a membership test here was n squared)
    out = []
    for k in sorted(groups, key=lambda k: (k[0], TYPE_ORDER.get(k[1], 99), k[1], -(groups[k]["dns"] or [0])[0], k[3], k[4], k[5])):
        g = groups[k]
        g["qty"] = round(g["qty"], 2) if g["unit"] == "m" else g["qty"]
        if "qty_mm" in g:
            g["qty_mm"] = round(g["qty_mm"], 1)
            for s in g["by_service"].values():
                s["m"] = round(s["m"], 2)
                s["hl"] = list(dict.fromkeys(s["hl"]))
                s["layers"] = list(dict.fromkeys(s["layers"]))
            g["layers"] = list(dict.fromkeys(g["layers"]))
        g["tags"] = sorted(g["tags"], key=_tag_key)
        g["hl"] = list(dict.fromkeys(g["hl"]))
        g["services"] = sorted(g["services"])
        g["material_name"] = MATERIAL_NAME.get(g["material"], g["material"])
        g["family_he"] = FAMILY_HE[g["family"]]
        g["unit_he"] = "מ'" if g["unit"] == "m" else "יח'"
        descs = g.pop("descs")
        g["desc"] = descs[0] if descs else ""
        out.append(g)
    for i, g in enumerate(out, 1):
        g["line"] = f"L{i}"
    return out


def label(line: dict) -> str:
    parts = [line["type_he"], line.get("size_label") or line["size"], line["rating"], line["material"]]
    return " ".join(p for p in parts if p)


# ---------------------------------------------------------------- catalogue and pricing
def catalog() -> dict:
    return json.loads((ROOT_DATA() / "engbom_catalog.json").read_text(encoding="utf-8"))


def tender_spec() -> dict:
    return json.loads((ROOT_DATA() / "engbom_tender.json").read_text(encoding="utf-8"))


def _cat_index(cat: dict) -> dict:
    idx = {}
    for c in cat["items"]:
        # both spellings: equipment keeps inch sizes ("8in" vessel), piping turns them into DN
        for to_dn in (True, False):
            k = (c["type"], norm_size(c["size"], to_dn=to_dn)[0], norm_rating(c["rating"])[0], norm_material(c["material"]))
            idx.setdefault(k, c)
    return idx


def labour_basis(line: dict, cat: dict) -> dict:
    """The example hour norm of one line, every factor shown: hours = qty x base x material x size."""
    lab = cat["labour"]
    base = lab["hours"].get(line["type"], lab["hours"].get(line["family"], 1.0))
    mf = lab["material_factor"].get(line["material"], 1.0)
    dn = (line["dns"] or [50])[0]
    sf = round(max(1.0, dn / 50), 3) if line["family"] in lab["size_factor_families"] else 1.0
    return {"qty": line["qty"], "base": base, "per": "מ'" if line["unit"] == "m" else "יח'", "material_factor": mf,
            "size_factor": sf, "dn": dn if sf != 1.0 else None, "hours": round(line["qty"] * base * mf * sf, 2)}


def labour_hours(line: dict, cat: dict) -> float:
    return labour_basis(line, cat)["hours"]


def price_lines(bom: list[dict], no_length: str, cat: dict | None = None) -> None:
    """Adds price fields to each line. A line with no exact match (type, size, rating, material) is not
    priced and says why. Nothing is guessed. no_length: why pipe lengths cannot be taken from this drawing
    (NTS, a scale that is not a number), or empty."""
    cat = cat or catalog()
    idx = _cat_index(cat)
    for ln in bom:
        ln.update(priced=False, unit_price=None, material_cost=None, hours=None, hours_basis=None, catalog_id=None, reason="")
        miss = [n for n, v in (("SIZE", ln["size"]), ("PN", ln["rating"]), ("MAT", ln["material"])) if not v]
        if ln["family"] == "pipe" and no_length:
            ln["reason"] = no_length
            continue
        if miss:
            ln["reason"] = "חסר בשרטוט: " + ", ".join(miss)
            continue
        c = idx.get((ln["type"], ln["size"], ln["rating"], ln["material"]))
        if not c:
            ln["reason"] = "אין פריט מתאים בקטלוג: דורש מחיר מספק"
            continue
        hb = labour_basis(ln, cat)
        ln.update(priced=True, unit_price=c["price_ils"], catalog_id=c["id"], catalog_desc=c.get("desc", ""),
                  material_cost=round(ln["qty"] * c["price_ils"], 2), hours=hb["hours"], hours_basis=hb)


def quote(an: dict, rate: float, overhead_pct: float, margin_pct: float) -> dict:
    """Totals, recomputed here from the priced lines. Unpriced lines are listed and stay out of every sum."""
    cat = catalog()
    lines = [ln for ln in an["bom"] if ln["priced"]]
    materials = round(sum(ln["material_cost"] for ln in lines), 2)
    hours = round(sum(ln["hours"] for ln in lines), 2)
    labour = round(hours * rate, 2)
    overhead = round((materials + labour) * overhead_pct / 100, 2)
    margin = round((materials + labour + overhead) * margin_pct / 100, 2)
    total = round(materials + labour + overhead + margin, 2)
    t = an["title"]
    open_checks = [{"key": c["key"], "title": c["title"], "status": c["status"], "status_he": c["status_he"],
                    "first": c["findings"][0]["text"] if c["findings"] else c.get("note", "")}
                   for c in an["checks"] if c["status"] in ("fail", "warn")]
    excl = list(cat["exclusions"])
    for ln in an["bom"]:  # the membrane elements inside the vessels are bought separately: say how many
        m = re.search(r"(\d{1,2})\s*ELEMENTS?", ln.get("desc", "").upper()) if ln["type"] == "ro_vessel" else None
        if m:
            k = int(m.group(1))
            excl.insert(0, f"אלמנטים של ממברנות בתוך כלי הלחץ: {ln['qty'] * k} ({ln['qty']} כלים × {k}). לא בהצעה, מתומחרים מול ספק הממברנות")
    return {
        "id": an["id"], "dwg_no": t["dwg_no"], "rev": t["rev"], "title": t["title"], "currency": "ILS",
        "inputs": {"rate": rate, "overhead_pct": overhead_pct, "margin_pct": margin_pct},
        "lines": [{"line": ln["line"], "label": label(ln), "qty": ln["qty"], "unit": ln["unit"], "unit_he": ln["unit_he"],
                   "unit_price": ln["unit_price"], "material_cost": ln["material_cost"], "hours": ln["hours"],
                   "hours_basis": ln.get("hours_basis"), "tags": ln["tags"]} for ln in lines],
        "totals": {"materials": materials, "labour_hours": hours, "labour": labour, "overhead": overhead,
                   "margin": margin, "total_before_vat": total},
        "unpriced": [{"line": ln["line"], "label": label(ln), "qty": ln["qty"], "unit_he": ln["unit_he"],
                      "tags": ln["tags"] or ln.get("layers", []), "reason": ln["reason"]} for ln in an["bom"] if not ln["priced"]],
        "open_checks": open_checks,
        "tender_open": [{"id": r["id"], "title": r["title"], "status": r["status"], "status_he": r["status_he"], "detail": r["detail"]}
                        for r in an["tender"]["rows"] if r["status"] != "met"],
        "validity_days": cat["defaults"]["validity_days"], "exclusions": excl,
        "formula": ("עבודה = שעות × תעריף. תקורה = אחוז מ(חומרים + עבודה). תוספת רווח = אחוז על העלות, "
                    "כלומר על (חומרים + עבודה + תקורה). שורות בלי מחיר לא נכנסות לסכום, גם לא שעות העבודה שלהן."),
        "hours_formula": ("שעות לשורה, לפי נורמות לדוגמה: כמות × שעות בסיס לסוג × מקדם חומר × מקדם קוטר. "
                          "מקדם קוטר = max(1, DN/50), רק לצנרת, מגופים ואביזרים. בצנרת: שעות למטר."),
        "note": cat["_note"],
    }


def bounds() -> dict:
    return catalog()["bounds"]


def check_inputs(rate: float, overhead_pct: float, margin_pct: float) -> None:
    b = bounds()
    for name, v, (lo, hi) in (("תעריף שעה", rate, b["rate"]), ("תקורה", overhead_pct, b["overhead_pct"]),
                              ("תוספת רווח", margin_pct, b["margin_pct"])):
        if v is None or not math.isfinite(v) or not lo <= v <= hi:
            raise ValueError(f"{name} מחוץ לטווח {lo} עד {hi}")


# ---------------------------------------------------------------- checks
def _check(key, title, status, findings=None, note=""):
    return {"key": key, "title": title, "status": status, "status_he": STATUS_HE[status], "findings": findings or [], "note": note}


def scale_status(scale: str, found: bool) -> tuple[str, str]:
    """(status, why pipe lengths are not measured or ""). ok: a numeric scale (1:20, 1/50, 1=1). missing: blank,
    a dash or no title block: lengths are taken, with a warning. nts and text (AS NOTED, NONE, VARIES): the
    drawing does not say what a millimetre on it is, so pipe is listed and not priced."""
    s = (scale or "").strip().upper()
    if re.search(r"\bN\.?\s?T\.?\s?S\.?(?=\W|$)|NOT\s+TO\s+SCALE", s):
        return "nts", "שרטוט NTS: אורך הצנרת לא נמדד מהשרטוט"
    if not re.sub(r"[\s\-–_.:/]", "", s):
        return "missing", ""
    if re.fullmatch(r"(?:SCALE\s*:?\s*)?\d+(?:\.\d+)?\s*[:/=]\s*\d+(?:\.\d+)?|FULL(?:\s+SIZE)?", s):
        return "ok", ""
    return "text", f"קנה המידה \"{cut(scale, 30)}\" אינו מספר: אורך הצנרת לא נמדד מהשרטוט"


def run_checks(items, pipes, bom, walk, units, title, scale, prev) -> list[dict]:
    out = []
    # 1. duplicated tags
    cnt = Counter(it["tag"] for it in items if it["tag"])
    dups = [(t, n) for t, n in cnt.items() if n > 1]
    hl_of_tag: dict = {}  # one pass, not one scan of every item per duplicated tag
    for it in items:
        if it["tag"]:
            hl_of_tag.setdefault(it["tag"], []).append(it["hl"])
    out.append(_check("dup_tags", "תגים כפולים", "fail" if dups else "ok",
                      [{"text": f"{t} מופיע {n} פעמים", "tags": [t], "hl": hl_of_tag[t]}
                       for t, n in sorted(dups, key=lambda x: _tag_key(x[0]))],
                      "" if dups else "כל תג מופיע פעם אחת"))
    # 2. missing attributes
    miss = []
    for it in sorted(items, key=lambda i: _tag_key(i["tag"])):
        if not it["missing"]:
            continue
        who = it["tag"] or f"{it['block']} בלי תג, בנקודה ({it['x']:.0f}, {it['y']:.0f})"
        miss.append({"text": f"{who}: חסר {', '.join(it['missing'])}", "tags": [it["tag"]] if it["tag"] else [], "hl": [it["hl"]]})
    bad: dict = {}
    for p in pipes:
        if not (p["size"] and p["material"] and p["rating"]):
            bad.setdefault(p["layer"], {})[p["hl"]] = None
    for lay in sorted(bad):
        miss.append({"text": f"שכבת צנרת {lay}: חסר DN, חומר או PN בשם השכבה", "tags": [lay], "hl": list(bad[lay])})
    out.append(_check("missing_attrs", "תכונות חסרות", "fail" if miss else "ok", miss,
                      "" if miss else "לכל פריט יש TAG, SIZE, PN ו-MAT"))
    # 3. no catalogue match (priced lines are known by now)
    un = [ln for ln in bom if not ln["priced"]]
    out.append(_check("no_price", "פריטים בלי התאמה בקטלוג", "warn" if un else "ok",
                      [{"text": f"{ln['line']} {label(ln)}: {ln['reason']}" + (f" ({', '.join(ln['tags'])})" if ln["tags"] else ""),
                        "tags": ln["tags"], "hl": ln["hl"]} for ln in un], "" if un else "לכל שורה יש מחיר בקטלוג"))
    # 4. a pipe size with no fittings of that size and material in the drawing
    fit = {(dn, it["material"]) for it in items if it["family"] == "fitting" for dn in it["dns"]}
    nofit = []
    for ln in (x for x in bom if x["family"] == "pipe" and x["dns"]):
        dn = ln["dns"][0]
        if (dn, ln["material"]) not in fit:
            nofit.append({"text": f"{ln['size']} {ln['material']}: {ln['qty']:.2f} מ' צנרת ואין בשרטוט אף אביזר בקוטר הזה. "
                                  "חסרים מסעפים או קשתות, או שמוסיפים אותם מאיזומטריה", "tags": ln["layers"], "hl": ln["hl"]})
    out.append(_check("pipe_no_fittings", "קוטר צנרת בלי אביזרים", "warn" if nofit else "ok", nofit,
                      "" if nofit else "לכל קוטר צנרת יש לפחות אביזר אחד בשרטוט"))
    # 5. counts against the previous revision
    if prev:
        out.append(_check("rev_compare", f"כמויות מול Rev {prev['rev']}", "warn" if prev["changes"] else "ok",
                          [{"text": c["text"], "tags": c.get("tags", []), "hl": c.get("hl", [])} for c in prev["changes"]],
                          "" if prev["changes"] else f"אין שינוי בכמויות מול Rev {prev['rev']}"))
    else:
        out.append(_check("rev_compare", "כמויות מול הגרסה הקודמת", "skip", [],
                          f"לא נטענה גרסה קודמת של {title['dwg_no'] or 'השרטוט'}. טען אותה, וההשוואה תרוץ לבד"))
    # 6. unknown blocks
    unk = [{"text": f"בלוק {n} ({c} מופעים) לא מוכר ולא נכנס לכתב הכמויות", "tags": [n], "hl": []}
           for n, c in sorted(walk.unknown.items())]
    out.append(_check("unknown_blocks", "בלוקים לא מוכרים", "warn" if unk else "ok", unk,
                      "" if unk else "כל הבלוקים בשרטוט מוכרים"))
    # 7. units and scale
    uf = []
    if units["assumed"]:
        uf.append({"text": f"יחידות השרטוט לא מוגדרות ($INSUNITS={units['insunits']}). הונח מילימטר", "tags": [], "hl": []})
    st, _why = scale
    if st == "nts":
        uf.append({"text": "השרטוט מסומן NTS (לא בקנה מידה): אורכי הצנרת לא נמדדים ולא מתומחרים", "tags": [], "hl": []})
    elif st == "text":
        uf.append({"text": f"קנה המידה בטבלת השרטוט הוא \"{cut(title['scale'], 30)}\", לא מספר: אורכי הצנרת לא מתומחרים",
                   "tags": [], "hl": []})
    elif st == "missing":
        uf.append({"text": "קנה המידה לא צוין בטבלת השרטוט. אורכי הצנרת נמדדו מהגאומטריה ביחידות השרטוט: בדוק שהם נכונים",
                   "tags": [], "hl": []})
    if walk.pipe_like_other:
        uf.append({"text": "בשכבות הצנרת יש ישויות שלא נמדדו: " + ", ".join(f"{k} ×{v}" for k, v in walk.pipe_like_other.items()),
                   "tags": [], "hl": []})
    out.append(_check("units_scale", "יחידות וקנה מידה", "warn" if uf else "ok", uf,
                      "" if uf else f"יחידות: {units['name']}, קנה מידה {title['scale']}"))
    return out


def compare(bom: list[dict], items: list[dict], prev_an: dict) -> dict:
    key = lambda ln: (ln["type"], ln["size"], ln["rating"], ln["material"])  # noqa: E731
    now = {key(ln): ln for ln in bom}
    old = {key(ln): ln for ln in prev_an["bom"]}
    changes = []
    for k in sorted(set(now) | set(old), key=lambda k: (k[0], k[1])):
        a, b = old.get(k), now.get(k)
        qa, qb = (a["qty"] if a else 0), (b["qty"] if b else 0)
        if abs(qa - qb) < 0.005:
            continue
        ref = b or a
        unit = ref["unit_he"]
        fmt = (lambda q: f"{q:.2f}") if ref["unit"] == "m" else (lambda q: f"{q:g}")
        changes.append({"text": f"{label(ref)}: {fmt(qa)} {unit} ב-Rev {prev_an['title']['rev']}, {fmt(qb)} {unit} עכשיו",
                        "tags": (b or {}).get("tags", []), "hl": (b or {}).get("hl", []), "before": qa, "now": qb})
    tags_now = {it["tag"] for it in items if it["tag"]}
    tags_old = {it["tag"] for it in prev_an["items"] if it["tag"]}
    if tags_old - tags_now:
        changes.append({"text": "תגים שהיו ואינם: " + _names(sorted(tags_old - tags_now, key=_tag_key), 40), "tags": []})
    if tags_now - tags_old:
        added = sorted(tags_now - tags_old, key=_tag_key)
        new = set(added)
        changes.append({"text": "תגים חדשים: " + _names(added, 40), "tags": added,
                        "hl": [it["hl"] for it in items if it["tag"] in new]})
    return {"id": prev_an["id"], "rev": prev_an["title"]["rev"], "changes": changes}


# ---------------------------------------------------------------- tender compliance
def _row(req, status, detail, tags=None, hl=None):
    return {"id": req["id"], "title": req["title"], "text": req["text"], "status": status, "status_he": TENDER_HE[status],
            "detail": detail, "tags": tags or [], "hl": hl or []}


def _names(xs: list[str], n: int = 12) -> str:
    return ", ".join(xs[:n]) + (f" ועוד {len(xs) - n}" if len(xs) > n else "")


def _rating_txt(t: dict) -> str:
    r = t["rating"] or "ריק"
    return f"{r} (PN{t['bar']:g} נומינלי)" if r.startswith("CL") and t["bar"] is not None else r


def _loc_tokens(loc: str) -> list[str]:
    return [x for x in re.split(r"[\s,;/()]+", loc or "") if x]


def tender_check(items: list[dict], bom: list[dict], title: dict, spec: dict | None = None) -> dict:
    spec = spec or tender_spec()
    pipes = [ln for ln in bom if ln["family"] == "pipe"]
    # one record per thing the tender can talk about: each tagged or untagged item, and each service of each
    # pipe line (a line that carries HP and CHEM is judged twice, never by its first service only)
    things = [{"name": it["tag"] or f"{it['block']}@({it['x']:.0f},{it['y']:.0f})", "type": it["type"], "service": it["service"],
               "material": it["material"], "bar": it["bar"], "rating": it["rating"], "hl": [it["hl"]]} for it in items]
    for ln in pipes:
        for svc, s in sorted((ln.get("by_service") or {"": {"layers": ln["layers"], "hl": ln["hl"]}}).items()):
            things.append({"name": "/".join(s["layers"]), "type": "pipe", "service": svc, "material": ln["material"],
                           "bar": ln["bar"], "rating": ln["rating"], "hl": s["hl"]})
    rows = []
    pumps = sorted([it for it in items if it["type"] in ("metering_pump", "pump")], key=lambda i: _tag_key(i["tag"]))
    no_tag = [f"{p['block']}@({p['x']:.0f},{p['y']:.0f})" for p in pumps if not p["tag"]]
    for req in spec["requirements"]:
        r = req["rule"]
        if r == "material_by_service":
            only = req.get("only_for_types", {})  # material -> the item types it is allowed for (FRP: vessels and pipe)
            bad, unk, unk_svc, used = [], [], [], []
            for t in things:
                allowed = req["allowed"].get(t["service"])
                if not t["service"] or not t["material"]:
                    unk.append(t)
                elif allowed is None:
                    unk_svc.append(t)
                elif t["material"] not in allowed:
                    bad.append((t, f"{t['material']} בשירות {t['service']}, מותר {'/'.join(allowed)}"))
                elif t["material"] in only and t["service"] in only[t["material"]]["services"] and t["type"] not in only[t["material"]]["types"]:
                    bad.append((t, f"{t['material']} בשירות {t['service']} מותר רק ל{only[t['material']]['he']}"))
                else:
                    used.append(t)
            notes = []
            if unk_svc:
                notes.append("SERVICE לא מוכר בנספח: " + _names([f"{t['name']} ({t['service']})" for t in unk_svc]))
            if unk:
                notes.append("חסר SERVICE או MAT: " + _names([t["name"] for t in unk]))
            if bad:
                rows.append(_row(req, "not_met", "; ".join(f"{t['name']}: {why}" for t, why in bad[:12]) + ("; " + "; ".join(notes) if notes else ""),
                                 [t["name"] for t, _ in bad], [h for t, _ in bad for h in t["hl"]]))
            elif notes:
                rows.append(_row(req, "unknown", "; ".join(notes), [t["name"] for t in unk_svc + unk],
                                 [h for t in unk_svc + unk for h in t["hl"]]))
            else:
                rows.append(_row(req, "met", f"{len(used)} פריטים ושורות צנרת נבדקו, כל אחד לפי השירות שלו", [], []))
        elif r == "min_rating_by_service":
            bad, unk, unk_svc, n = [], [], [], 0
            for t in things:
                if t["type"] in req.get("exclude_types", []):
                    continue
                if not t["service"]:
                    unk.append(t)
                    continue
                need = req["min_bar"].get(t["service"])
                if need is None:
                    unk_svc.append(t)
                elif t["bar"] is None:
                    unk.append(t)
                elif t["bar"] < need:
                    bad.append((t, need))
                else:
                    n += 1
            notes = []
            if unk_svc:
                notes.append("SERVICE לא מוכר בנספח: " + _names([f"{t['name']} ({t['service']})" for t in unk_svc]))
            if unk:
                notes.append("אין SERVICE או דירוג לחץ שאפשר להשוות: " + _names([f"{t['name']} ({_rating_txt(t)})" for t in unk]))
            if bad:
                rows.append(_row(req, "not_met", "; ".join(f"{t['name']}: {_rating_txt(t)}, נדרש לפחות PN{need:g}" for t, need in bad[:12])
                                 + ("; " + "; ".join(notes) if notes else ""),
                                 [t["name"] for t, _ in bad], [h for t, _ in bad for h in t["hl"]]))
            elif notes:
                rows.append(_row(req, "unknown", "; ".join(notes), [t["name"] for t in unk_svc + unk], [h for t in unk_svc + unk for h in t["hl"]]))
            elif not n:
                rows.append(_row(req, "unknown", "אין בשרטוט פריטים שהדרישה חלה עליהם"))
            else:
                rows.append(_row(req, "met", f"{n} פריטים ושורות צנרת עומדים במינימום לשירות שלהם"))
        elif r == "duty_standby":
            if not pumps:
                rows.append(_row(req, "unknown", "אין משאבות בשרטוט הזה. אם הן בשרטוט אחר, בודקים אותו"))
                continue
            if no_tag:
                rows.append(_row(req, "unknown", "יש משאבות בלי תג, ולכן אי אפשר לשייך אותן לשירות: " + _names(no_tag),
                                 [], [p["hl"] for p in pumps if not p["tag"]]))
                continue
            groups = defaultdict(list)
            for p in pumps:
                groups[re.sub(r"[A-Z]$", "", p["tag"])].append(p)
            bad, unk = [], []
            for stem, ps in groups.items():
                duties = {p["duty"] for p in ps}
                if "" in duties:
                    unk.append(stem)
                elif not ({"DUTY", "STANDBY"} <= duties):
                    bad.append(f"{stem}: {len(ps)} משאבות, {'/'.join(sorted(duties))}")
            tags = [p["tag"] for p in pumps]
            if bad:
                rows.append(_row(req, "not_met", "; ".join(bad), tags, [p["hl"] for p in pumps]))
            elif unk:
                rows.append(_row(req, "unknown", "חסרה התכונה DUTY: " + ", ".join(unk), tags, [p["hl"] for p in pumps]))
            else:
                rows.append(_row(req, "met", "; ".join(f"{s}: " + " + ".join(f"{p['tag']} {p['duty']}" for p in ps)
                                                       for s, ps in groups.items()), tags, [p["hl"] for p in pumps]))
        elif r == "instrument_on_pump_discharge":
            if not pumps:
                rows.append(_row(req, "unknown", "אין משאבות בשרטוט הזה"))
                continue
            if no_tag:
                rows.append(_row(req, "unknown", "יש משאבות בלי תג, ולכן אי אפשר לדעת על איזו מהן המכשיר יושב: " + _names(no_tag),
                                 [], [p["hl"] for p in pumps if not p["tag"]]))
                continue
            inst = [it for it in items if it["type"] in req["types"]]
            no_loc = [it for it in inst if not it["loc"]]
            on_disch: dict = defaultdict(list)  # whole LOC token -> instruments whose LOC also says DISCH...
            for i in inst:
                toks = _loc_tokens(i["loc"])
                if any(x.startswith("DISCH") for x in toks):
                    for x in dict.fromkeys(toks):
                        on_disch[x].append(i)
            have, lack = [], []
            for p in pumps:  # whole tags only: P-1 is not on the discharge of P-10
                hit = on_disch.get(p["tag"], [])
                (have if hit else lack).append((p, hit))
            used = [i for _, h in have for i in h]
            if lack and no_loc:
                rows.append(_row(req, "unknown", "למשאבות " + _names([p["tag"] for p, _ in lack]) + " לא נמצא מכשיר, ויש מכשירים בלי LOC: "
                                 + _names([i["tag"] or i["block"] for i in no_loc]), [i["tag"] for i in no_loc], [i["hl"] for i in no_loc]))
            elif lack:
                rows.append(_row(req, "not_met", "אין מכשיר לחץ ביציאה של " + _names([p["tag"] for p, _ in lack]),
                                 [p["tag"] for p, _ in lack], [p["hl"] for p, _ in lack]))
            else:
                rows.append(_row(req, "met", "; ".join(f"{p['tag']}: " + _names([i["tag"] for i in h]) for p, h in have[:12])
                                 + (f"; ועוד {len(have) - 12} משאבות" if len(have) > 12 else ""),
                                 [i["tag"] for i in used], [i["hl"] for i in used]))
        elif r == "title_block_fields":
            if not title["found"]:
                rows.append(_row(req, "not_met", "לא נמצא בלוק TITLEBLOCK בשרטוט"))
                continue
            lack = [f for f in req["fields"] if not title["raw"].get(f)]
            rows.append(_row(req, "not_met", "חסר בטבלת השרטוט: " + ", ".join(lack)) if lack else
                        _row(req, "met", f"{title['dwg_no']} Rev {title['rev']}, נבדק על ידי {title['checked']}"))
        else:  # not_in_drawing: never decided by the drawing
            rows.append(_row(req, "unknown", req["why"]))
    return {"title": spec["title"], "note": spec["_note"], "rows": rows,
            "counts": dict(Counter(r["status"] for r in rows))}


# ---------------------------------------------------------------- the picture: DXF to inline SVG
class _Budget:
    """What the picture may still spend: primitives drawn, entities visited (drawn or not), and the clock."""

    def __init__(self, clock: _Clock):
        self.prims, self.visits, self.clock = MAX_PRIMS, MAX_ENTITIES, clock

    def visit(self, n: int = 1) -> bool:
        self.visits -= n
        if self.visits % 500 == 0:
            self.clock.check()
        return self.visits >= 0


def _prim_ok(p) -> bool:
    if p[0] in ("pl", "pg"):
        return all(_ok(a, b) for a, b in p[1])
    return _ok(*[v for v in p[1:] if isinstance(v, (int, float))])


def _prims(e, out: list, depth: int, b: _Budget) -> None:
    """Primitives of one entity. Blocks are opened to the same depth as the BOM walk; every visited entity,
    drawn or not, is paid for, so a block of 300 points nested ten wide four deep cannot run for minutes."""
    if b.prims <= 0 or not b.visit():
        return
    t = e.dxftype()
    try:
        if t == "INSERT":
            if depth >= MAX_DEPTH:
                return
            n = _mcount(e)
            if n > 1 and not b.visit(n - 1):
                return
            for one in (e.multi_insert() if n > 1 else [e]):
                for v in one.virtual_entities():
                    _prims(v, out, depth + 1, b)
                for a in one.attribs[:64]:
                    _prims(a, out, depth + 1, b)
            return
        if t == "DIMENSION":
            if depth >= MAX_DEPTH:
                return
            for v in e.virtual_entities():
                _prims(v, out, depth + 1, b)
            return
        start = len(out)
        if t == "LINE":
            s, d = e.dxf.start, e.dxf.end
            out.append(("l", s.x, s.y, d.x, d.y))
        elif t == "CIRCLE":
            c = e.dxf.center
            out.append(("c", c.x, c.y, e.dxf.radius))
        elif t in ("LWPOLYLINE", "POLYLINE", "ARC", "ELLIPSE", "SPLINE"):
            from ezdxf import path as ezpath

            p = ezpath.make_path(e)
            bb = ezpath.bbox([p])
            if bb.has_data and not _ok(bb.size.x, bb.size.y):
                return
            d = max(bb.size.x, bb.size.y, 1e-9) * 0.01 if bb.has_data else 1.0
            pts = [(v.x, v.y) for v in p.flattening(d)][:2000]
            if len(pts) > 1:
                out.append(("pl", pts))
        elif t in ("SOLID", "TRACE"):
            pts = [(v.x, v.y) for v in e.wcs_vertices()]
            out.append(("pg", pts))
        elif t in ("TEXT", "ATTRIB"):
            if t == "ATTRIB" and e.is_invisible:
                return
            txt = cut(e.plain_text().strip())
            if not txt:
                return
            al, p1, p2 = e.get_placement()
            n = al.name
            if n in ("ALIGNED", "FIT") and p2 is not None:
                p1, anchor, base = (p1 + p2) / 2, "middle", "alphabetic"
            else:
                anchor = "end" if n.endswith("RIGHT") else "middle" if (n.endswith("CENTER") or n == "MIDDLE") else "start"
                base = "hanging" if n.startswith("TOP") else "central" if n.startswith("MIDDLE") else "alphabetic"
            is_tag = t == "ATTRIB" and (e.dxf.tag or "").upper() in ATTR_ALIASES["TAG"]
            out.append(("t", p1.x, p1.y, abs(e.dxf.height), e.dxf.get("rotation", 0.0) % 360, txt, anchor, base, is_tag))
        elif t == "MTEXT":
            lines = [cut(x) for x in e.plain_text(split=True)[:40] if x.strip()][:20]
            ap, h, ins = e.dxf.get("attachment_point", 1), abs(e.dxf.get("char_height", 2.5)), e.dxf.insert
            anchor = {1: "start", 4: "start", 7: "start", 2: "middle", 5: "middle", 8: "middle"}.get(ap, "end")
            for k, s in enumerate(lines):
                out.append(("t", ins.x, ins.y - k * h * 1.6 - h, h, e.dxf.get("rotation", 0.0) % 360, s, anchor, "alphabetic", False))
        else:
            return
        if not all(_prim_ok(p) for p in out[start:]):  # NaN, inf or absurd: not drawn
            del out[start:]
            return
        b.prims -= len(out) - start
    except ValueError as err:
        if "שניות" in str(err):  # the clock: stop the whole analysis, not just this entity
            raise
        return
    except Exception:
        return  # one entity ezdxf cannot draw does not stop the picture


def render_svg(doc, cls_of, clock: _Clock | None = None) -> tuple[str, str]:
    """Model space as SVG. Every top-level entity is one <g data-eb="handle"> so the page can highlight it."""
    b, groups = _Budget(clock or _Clock()), []
    for e in doc.modelspace():
        prims: list = []
        _prims(e, prims, 0, b)
        if prims:
            groups.append((e.dxf.handle, cls_of(e), prims))
    xs, ys = [], []
    for _, _, prims in groups:
        for p in prims:
            if p[0] == "l":
                xs += [p[1], p[3]]
                ys += [p[2], p[4]]
            elif p[0] == "c":
                xs += [p[1] - p[3], p[1] + p[3]]
                ys += [p[2] - p[3], p[2] + p[3]]
            elif p[0] in ("pl", "pg"):
                xs += [q[0] for q in p[1]]
                ys += [q[1] for q in p[1]]
            else:
                xs += [p[1]]
                ys += [p[2], p[2] + p[3]]
    if not xs:
        return "", "אין בשרטוט ישויות שאפשר לצייר"
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    w, h = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
    k = 2400 / max(w, h)
    pad = 12
    W, H = w * k + 2 * pad, h * k + 2 * pad
    X = lambda x: f"{(x - x0) * k + pad:.1f}"  # noqa: E731
    Y = lambda y: f"{(y1 - y) * k + pad:.1f}"  # noqa: E731
    esc = html.escape
    # the first view is the process area (pipes and items), not the empty sheet around it; the page can switch
    cx, cy = [], []
    for _, cls, prims in groups:
        if cls.startswith("pp") or cls in ("sy", "uk"):
            for p in prims:
                if p[0] == "l":
                    cx += [p[1], p[3]]
                    cy += [p[2], p[4]]
                elif p[0] == "c":
                    cx += [p[1] - p[3], p[1] + p[3]]
                    cy += [p[2] - p[3], p[2] + p[3]]
                elif p[0] in ("pl", "pg"):
                    cx += [q[0] for q in p[1]]
                    cy += [q[1] for q in p[1]]
                else:
                    cx += [p[1]]
                    cy += [p[2], p[2] + p[3]]
    sheet = f"0 0 {W:.0f} {H:.0f}"
    view = sheet
    if cx:
        m = 0.04 * max(max(cx) - min(cx), max(cy) - min(cy))
        vx0, vx1 = max(min(cx) - m, x0), min(max(cx) + m, x1)
        vy0, vy1 = max(min(cy) - m, y0), min(max(cy) + m, y1)
        if (vx1 - vx0) * (vy1 - vy0) < 0.85 * w * h:
            view = f"{float(X(vx0)):.0f} {float(Y(vy1)):.0f} {(vx1 - vx0) * k:.0f} {(vy1 - vy0) * k:.0f}"
    # the smallest item tag, in SVG units: the page picks its first zoom so that this text is readable
    tags = [p[3] * k for _, cls, prims in groups if cls == "sy" for p in prims if p[0] == "t" and p[8] and p[3] > 0]
    mintag = min(tags) if tags else 0.0
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="{view}" data-sheet="{sheet}" data-proc="{view}" '
             f'data-mintag="{mintag:.2f}" class="px-eng-svg" '
             f'direction="ltr" font-family="Arial, Helvetica, sans-serif" role="img" aria-label="השרטוט">']
    for hdl, cls, prims in groups:
        body = []
        for p in prims:
            if p[0] == "l":
                body.append(f'<line x1="{X(p[1])}" y1="{Y(p[2])}" x2="{X(p[3])}" y2="{Y(p[4])}"/>')
            elif p[0] == "c":
                body.append(f'<circle cx="{X(p[1])}" cy="{Y(p[2])}" r="{p[3] * k:.1f}"/>')
            elif p[0] == "pl":
                body.append('<polyline points="' + " ".join(f"{X(a)},{Y(b)}" for a, b in p[1]) + '"/>')
            elif p[0] == "pg":
                body.append('<polygon class="f" points="' + " ".join(f"{X(a)},{Y(b)}" for a, b in p[1]) + '"/>')
            else:
                _, x, y, hh, rot, txt, anchor, base, _tag = p
                tr = f' transform="rotate({-rot:.1f} {X(x)} {Y(y)})"' if rot else ""
                body.append(f'<text x="{X(x)}" y="{Y(y)}" font-size="{max(hh * k, 0.5):.1f}" text-anchor="{anchor}" '
                            f'dominant-baseline="{base}"{tr}>{esc(txt)}</text>')
        parts.append(f'<g data-eb="{esc(hdl)}" class="{cls}">' + "".join(body) + "</g>")
    parts.append("</svg>")
    note = ("" if b.prims > 0 and b.visits >= 0 else
            f"השרטוט גדול: צוירו רק {MAX_PRIMS - max(b.prims, 0):,} הצורות הראשונות")
    return "".join(parts), note


# ---------------------------------------------------------------- the whole analysis of one file
PUBLIC_DROP = ("items",)  # kept on the server for the revision comparison; the page does not need them


def public(an: dict) -> dict:
    """What the API sends: the analysis without the per-item list (the BOM carries the tags)."""
    return {k: v for k, v in an.items() if k not in PUBLIC_DROP}


MAX_HL = 400  # highlight handles per row: enough to light a line on the picture, not 20,000 ids per row


def _cap_hl(x):
    """Every "hl" list in the result, cut to MAX_HL handles (the row keeps the true count in hl_total)."""
    if isinstance(x, dict):
        for k, v in list(x.items()):
            if k == "hl" and isinstance(v, list) and len(v) > MAX_HL:
                x["hl_total"] = len(v)
                x["hl"] = v[:MAX_HL]
            else:
                _cap_hl(v)
    elif isinstance(x, list):
        for v in x:
            _cap_hl(v)
    return x


def analyse_bytes(data: bytes, meta: dict, prev_lookup=None) -> dict:
    """Read a DXF and return everything the screen shows except the quote totals. Every refusal is a
    ValueError with a Hebrew reason; anything else that goes wrong on a hostile file becomes one too."""
    clock = _Clock()
    doc = read_doc(data)
    try:
        an = _analyse(doc, meta, prev_lookup, clock)
    except (ValueError, RuntimeError, LookupError):
        raise
    except RecursionError as e:
        raise ValueError("הבלוקים בשרטוט מקוננים זה בתוך זה בלי סוף. השרטוט לא נותח") from e
    except Exception as e:  # a hostile file must give a reason, never a 500
        raise ValueError(f"השרטוט לא נותח: ישות שלא נקראה ({type(e).__name__})") from e
    for k in ("bom", "checks", "tender"):
        _cap_hl(an.get(k))
    try:  # proven serialisable and small enough before anything is kept or sent
        size = len(json.dumps(public(an), ensure_ascii=False, allow_nan=False))
    except (ValueError, TypeError) as e:
        raise ValueError(BAD_COORD) from e
    if size > MAX_RESPONSE:
        raise ValueError(f"תוצאת הניתוח גדולה מדי להצגה ({size / 1e6:.1f}MB, עד {MAX_RESPONSE / 1e6:.0f}MB). השרטוט מורכב מדי להדגמה")
    return an


def _analyse(doc, meta: dict, prev_lookup, clock: _Clock) -> dict:
    n = expanded_size(doc)
    if n > MAX_ENTITIES:
        raise ValueError(f"השרטוט גדול מדי לניתוח בהדגמה: פתיחת הבלוקים (כולל MINSERT) נותנת יותר מדי ישויות "
                         f"(עד {MAX_ENTITIES:,}, וישות בתוך בלוק נספרת פי {NESTED_COST})")
    walk = _Walk(doc, clock)
    try:
        ins = int(doc.header.get("$INSUNITS", 0) or 0)
    except (TypeError, ValueError):
        ins = 0
    uname, to_m = UNITS.get(ins, ("mm", 0.001))
    units = {"insunits": ins, "name": uname, "to_m": to_m, "assumed": ins not in UNITS}
    longest = max((p["units"] * to_m for p in walk.pipes), default=0.0)
    total = sum(p["units"] * to_m for p in walk.pipes)
    if longest > MAX_PIPE_M or total > MAX_PIPE_M:
        raise ValueError(f"אורך צנרת לא סביר: {total:,.0f} מ' בשרטוט אחד, {longest:,.0f} מ' בקטע אחד. "
                         f"בדוק את היחידות ($INSUNITS={ins}, נקרא כ-{uname}) ואת הקשתות בקווי הצנרת")
    tr = walk.titles[0] if walk.titles else {}
    title = {"found": bool(walk.titles), "raw": tr, "dwg_no": tr.get("DWG_NO", ""), "rev": tr.get("REV", ""),
             "title": tr.get("TITLE", ""), "scale": tr.get("SCALE", ""), "date": tr.get("DATE", ""),
             "drawn": tr.get("DRAWN", ""), "checked": tr.get("CHECKED", ""), "sheet": tr.get("SHEET", "")}
    scale = scale_status(title["scale"], title["found"])
    nts = scale[0] in ("nts", "text")
    items, pipes = walk.items, walk.pipes
    bom = build_bom(items, pipes, to_m)
    if len(bom) > MAX_BOM_LINES:  # refused here, before the checks and the picture spend time on it
        raise ValueError(f"השרטוט נותן {len(bom):,} שורות בכתב הכמויות, עד {MAX_BOM_LINES} בהדגמה. "
                         "בדוק את שמות שכבות הצנרת ואת התכונות של הבלוקים")
    price_lines(bom, scale[1])
    prev = None
    if prev_lookup and title["dwg_no"]:
        pa = prev_lookup(title["dwg_no"], title["rev"])
        if pa:
            prev = compare(bom, items, pa)
    checks = run_checks(items, pipes, bom, walk, units, title, scale, prev)
    tender = tender_check(items, bom, title)
    tender["rating_note"] = RATING_NOTE
    clock.check()

    handles_item = {it["hl"] for it in items}
    pipe_cls = {}
    for p in pipes:
        pipe_cls.setdefault(p["hl"], "pp s-" + (p["service"] or "x").lower())

    def cls_of(e):
        h = e.dxf.handle
        if h in pipe_cls:
            return pipe_cls[h]
        t = e.dxftype()
        if t == "INSERT":
            nm = cut(e.dxf.name).upper()
            return "tb" if nm in (TITLE_BLOCK, REV_ROW) else "sy" if h in handles_item else "uk"
        if t in ("TEXT", "MTEXT"):
            return "tx"
        return "fr"

    svg, svg_note = render_svg(doc, cls_of, clock)
    revisions = sorted([{"rev": r.get("REV", ""), "date": r.get("DATE", ""), "desc": r.get("DESC", "")} for r in walk.revrows[:50]],
                       key=lambda r: rev_key(r["rev"]))
    return {
        "id": meta.get("id"), "meta": meta, "title": title, "revisions": revisions, "units": units, "nts": nts,
        "scale_status": scale[0],
        "counts": {"items": len(items), "tagged": sum(1 for it in items if it["tag"]), "pipe_segments": len(pipes),
                   "unknown_blocks": sum(walk.unknown.values()), "lines": len(bom),
                   "pipe_m": round(sum(ln["qty"] for ln in bom if ln["unit"] == "m"), 2)},
        "items": items, "bom": bom, "checks": checks, "tender": tender, "prev": prev,
        "svg": svg, "svg_note": svg_note, "reads": READS, "length_note": LENGTH_NOTE,
        "price_note": catalog()["_note"],
    }


# ---------------------------------------------------------------- storage (runtime state under DATA_DIR)
def root() -> Path:
    return Path(config.DATA_DIR) / "engbom"


def backup_root() -> Path:
    """Removed drawings are moved here, never deleted: DATA_DIR/engbom/_removed. The listing skips it."""
    return root() / "_removed"


def samples_dir() -> Path:
    return ROOT_DATA() / "drawings"


def _dir(did: str) -> Path:
    if not ID_RE.match(did or ""):
        raise LookupError("מזהה שרטוט לא תקין")
    d = root() / did
    if not (d / "meta.json").exists():
        raise LookupError("השרטוט לא נמצא")
    return d


def _safe_name(name: str) -> str:
    return re.sub(r"[^\w.\-א-ת ]", "_", name or "drawing.dxf")[:80]


def _meta(d: Path) -> dict:
    try:
        return json.loads((d / "meta.json").read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError("קובץ הפרטים של השרטוט (meta.json) פגום") from e


def list_drawings() -> list[dict]:
    """Stored drawings, newest first. Only folders named like an id: _removed and requests.json are skipped,
    and a meta.json that does not read is listed as broken instead of breaking the list."""
    if not root().exists():
        return []
    out = []
    for d in sorted(root().iterdir(), reverse=True):
        if ID_RE.match(d.name) and (d / "meta.json").exists():
            try:
                out.append(_meta(d))
            except (ValueError, OSError):
                out.append({"id": d.name, "filename": "meta.json פגום", "broken": True})
    return out


def _stamp(did: str, src: Path, with_prev: bool) -> tuple:
    """What a cached analysis depends on: the file, and the other revisions of the same drawing number (only
    those change its comparison, so loading an unrelated drawing does not recompute it)."""
    st = src.stat()
    peers = ()
    if with_prev:
        me = next((m for m in list_drawings() if m["id"] == did), {})
        no = (me.get("dwg_no") or "").strip().upper()
        peers = tuple(sorted(m["id"] for m in list_drawings() if m["id"] != did and no and (m.get("dwg_no") or "").strip().upper() == no))
    return (st.st_mtime_ns, st.st_size, with_prev, peers)


def save_upload(data: bytes, filename: str, user: dict, sample: str | None = None) -> dict:
    """Check, parse and store a DXF. The file is analysed once, completely, and proven to serialise before
    anything is written: nothing is kept if it cannot be read. The same file twice is the same drawing."""
    check_bytes(data, filename)
    sha = hashlib.sha256(data).hexdigest()
    for m in list_drawings():
        if m.get("sha256") == sha:
            return {**get(m["id"]), "existing": True}
    did = time.strftime("%Y%m%d-%H%M%S") + "-" + secrets.token_hex(3)
    meta = {"id": did, "filename": _safe_name(filename), "bytes": len(data), "sha256": sha,
            "uploaded_at": time.strftime("%Y-%m-%dT%H:%M:%S"), "by": user.get("name"), "sample": sample}
    an = analyse_bytes(data, meta, _prev_lookup(did))  # raises ValueError on anything it cannot read
    t = an["title"]
    meta.update(dwg_no=cut(t["dwg_no"], 60), rev=cut(t["rev"], 12), title=cut(t["title"], 120), lines=an["counts"]["lines"])
    with _LOCK:
        d = root() / did
        d.mkdir(parents=True, exist_ok=False)
        (d / "source.dxf").write_bytes(data)
        (d / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
        _CACHE[(did, True)] = (_stamp(did, d / "source.dxf", True), an)
    return an


def save_sample(which: str, user: dict) -> dict:
    if which not in SAMPLES:
        raise ValueError("שרטוט דוגמה לא מוכר")
    p = samples_dir() / SAMPLES[which][0]
    if not p.exists():
        raise LookupError("שרטוט הדוגמה חסר בתיקייה data/drawings (הרץ את make_samples.py)")
    return save_upload(p.read_bytes(), p.name, user, sample=which)


def _prev_lookup(exclude: str):
    def find(dwg_no: str, rev: str):
        cands = [m for m in list_drawings() if m["id"] != exclude and (m.get("dwg_no") or "").strip().upper() == dwg_no.strip().upper()
                 and rev_key(m.get("rev", "")) < rev_key(rev)]
        if not cands:
            return None
        best = max(cands, key=lambda m: rev_key(m.get("rev", "")))
        return get(best["id"], with_prev=False)
    return find


def get(did: str, with_prev: bool = True) -> dict:
    d = _dir(did)
    src = d / "source.dxf"
    stamp = _stamp(did, src, with_prev)
    hit = _CACHE.get((did, with_prev))
    if hit and hit[0] == stamp:
        return hit[1]
    an = analyse_bytes(src.read_bytes(), _meta(d), _prev_lookup(did) if with_prev else None)
    if len(_CACHE) > 32:  # drop the oldest entry, not everything
        _CACHE.pop(next(iter(_CACHE)))
    _CACHE[(did, with_prev)] = (stamp, an)
    return an


def delete(did: str) -> str:
    """Move the drawing folder to DATA_DIR/engbom/_removed. Never a hard delete."""
    d = _dir(did)
    dest = backup_root() / f"{did}-removed-{time.strftime('%Y%m%d-%H%M%S')}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(d), str(dest))
    for k in [k for k in _CACHE if k[0] == did]:
        _CACHE.pop(k)
    return dest.relative_to(Path(config.DATA_DIR)).as_posix()


# ---------------------------------------------------------------- what was sent for approval
def _requests_path() -> Path:
    return root() / "requests.json"


def record_request(approval_id: str, q: dict, payload: dict) -> None:
    """The numbers a quote request was sent with, by approval id. A second send while it waits shows these."""
    p = _requests_path()
    with _LOCK:
        try:
            cur = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        except ValueError:
            cur = {}
        cur[approval_id] = {"inputs": q["inputs"], "totals": q["totals"], "unpriced": len(q["unpriced"]),
                            "open_checks": len(q["open_checks"]), "title": payload["title"], "request": payload["request"],
                            "evidence": payload["evidence"], "risk": payload["risk"], "action": payload["action"],
                            "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")


def sent_request(approval_id: str) -> dict | None:
    p = _requests_path()
    try:
        return json.loads(p.read_text(encoding="utf-8")).get(approval_id) if p.exists() else None
    except ValueError:
        return None


def reset(keep: Path) -> None:
    """Demo reset hook: the loaded drawings go to the reset's backup folder."""
    if root().exists() and any(root().iterdir()):
        shutil.move(str(root()), str(Path(keep) / "engbom"))
    _CACHE.clear()


# ---------------------------------------------------------------- CSV, with formula injection guarded
def _cell(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def bom_csv(an: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["line", "family", "type", "size", "rating", "material", "qty", "unit", "tags_or_layers", "services",
                "unit_price_ils_example", "material_cost_ils_example", "labour_hours", "priced", "reason"])
    for ln in an["bom"]:
        w.writerow([_cell(x) for x in (ln["line"], ln["family"], ln["type"], ln["size"], ln["rating"], ln["material"],
                                       ln["qty"], ln["unit"], " ".join(ln["tags"] or ln.get("layers", [])), " ".join(ln["services"]),
                                       ln["unit_price"], ln["material_cost"], ln["hours"], "yes" if ln["priced"] else "no",
                                       ln["reason"])])
    t = an["title"]
    w.writerow([])
    w.writerow([_cell(f"source: {an['meta'].get('filename', '')} {t['dwg_no']} Rev {t['rev']}. "
                      "Synthetic example prices, not a supplier quote.")])
    return buf.getvalue()


# ---------------------------------------------------------------- the approval request
def he_count(n: int, one: str, many: str) -> str:
    """'שורה אחת', '3 שורות'. one is the full singular phrase, many the plural noun."""
    return one if n == 1 else f"{n} {many}"


def request_payload(an: dict, q: dict) -> dict:
    t, tot = an["title"], q["totals"]
    ils = lambda v: f"₪{v:,.2f}"  # noqa: E731
    ev = [f"חומרים {ils(tot['materials'])}; עבודה {tot['labour_hours']:g} שעות (נורמות לדוגמה) × ₪{q['inputs']['rate']:g} = {ils(tot['labour'])}; "
          f"תקורה {q['inputs']['overhead_pct']:g}% = {ils(tot['overhead'])}; תוספת רווח על העלות {q['inputs']['margin_pct']:g}% = {ils(tot['margin'])}; "
          f"סה\"כ לפני מע\"מ {ils(tot['total_before_vat'])}",
          "המחירים מקטלוג לדוגמה, סינתטי. לא הצעת ספק"]
    if q["unpriced"]:
        ev.append(f"שורות בלי מחיר ({len(q['unpriced'])}), לא בסכום: "
                  + "; ".join(f"{u['line']} {u['label']} ({', '.join(u['tags'][:4])}): {u['reason']}" for u in q["unpriced"]))
    else:
        ev.append("כל השורות תומחרו")
    for c in q["open_checks"]:
        ev.append(f"בדיקה פתוחה ({c['status_he']}): {c['title']}: {c['first']}")
    for r in q["tender_open"]:
        ev.append(f"מכרז {r['id']} {r['title']}: {r['status_he']}. {r['detail']}")
    ev.append(f"מקור: {an['meta'].get('filename', '')}, sha256 {str(an['meta'].get('sha256', ''))[:12]}")
    fails = any(c["status"] == "fail" for c in an["checks"]) or any(r["status"] == "not_met" for r in an["tender"]["rows"])
    risk = "גבוה" if fails else "בינוני" if (q["unpriced"] or q["open_checks"]) else "נמוך"
    return {
        "title": f"הצעת מחיר: {t['title'] or an['meta'].get('filename', '')} ({t['dwg_no']} Rev {t['rev']})",
        "request": (f"טיוטת הצעת מחיר משרטוט {t['dwg_no']} Rev {t['rev']}: "
                    f"{he_count(len(q['lines']), 'שורה אחת מתומחרת', 'שורות מתומחרות')}, "
                    f"{he_count(len(q['unpriced']), 'שורה אחת', 'שורות')} בלי מחיר, "
                    f"{he_count(len(q['open_checks']), 'בדיקה פתוחה אחת', 'בדיקות פתוחות')}. סה\"כ לפני מע\"מ "
                    f"{ils(tot['total_before_vat'])}, בתוקף {q['validity_days']} ימים."),
        "evidence": ev, "risk": risk, "affected": [x for x in (t["dwg_no"], f"Rev {t['rev']}" if t["rev"] else "") if x],
        "action": "אחרי אישור מהנדס ההצעה יוצאת ללקוח. במצב הדגמה לא נשלח שום דבר",
        # the file's hash too: two different files with the same number and revision are two requests
        "ref": f"engbom:{t['dwg_no'] or an['id']}:{t['rev']}:{str(an['meta'].get('sha256', ''))[:10]}",
    }
