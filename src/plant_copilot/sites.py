"""Sites: one view over several plants of different kinds. Deterministic code, no language model.

Site A is the Hub's simulated desalination plant. Its numbers come from the existing tools
(plant_status, production_summary, anomalies, fouling_forecast, permit_check) through tools.call with
caller "plugin:sites", never from a second copy. Site B is a simulated municipal wastewater plant, the
teaching model in wwtp.py. Site C is not connected: it carries no numbers, only the list of what would
be needed to connect it.

Plant clock: the simulator writes its clock and its history start into the historian's meta table on every
tick (simulator._save_meta). This module reads them read-only (historian.open_ro), the same way the
plant_status tool reads the clock, so site B follows the same simulated hour as site A without importing web.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from functools import lru_cache

from . import config, tools, wwtp
from .historian import latest_ts, meta, open_ro

CALLER = "plugin:sites"
SEED = 7  # the simulator's default seed
WINDOW_DAYS = 14
REGISTRY = config.ROOT / "data" / "sites_registry.json"
STATUS_HE = {"live": "מחובר", "demo": "מדומה", "planned": "לא מחובר"}
PROPOSAL_REF = "sites-B-night-do"


def registry() -> dict:
    return json.loads(REGISTRY.read_text(encoding="utf-8"))


NO_HISTORIAN = "אין Historian זמין כרגע, ולכן אין נתונים של אתר A."
SEA_HE = {"open-meteo": "נתוני ים אמיתיים (Open-Meteo)", "open-meteo-cache": "נתוני ים אמיתיים מעותק שמור (Open-Meteo)",
          "synthetic": "נתוני ים סינתטיים (בלי חיבור לרשת)"}
A_STATUS_HE = {"ok": "תקין", "warning": "אזהרה", "breach": "מעל הגבול", "no_data": "אין נתונים"}


def plant_clock() -> dict:
    """History start, the last simulated hour and the plant clock, from the historian's meta table (read-only).
    `clock` is the hour the simulator will write next (the clock the top bar shows); `as_of` is the last hour
    already written, the newest data point."""
    try:
        con = open_ro()
    except (FileNotFoundError, sqlite3.Error):
        return {"available": False, "error": NO_HISTORIAN}
    try:
        m = meta(con)
        as_of = latest_ts(con)
    except sqlite3.Error:
        return {"available": False, "error": NO_HISTORIAN}
    finally:
        con.close()
    if not as_of or not m.get("start"):
        return {"available": False, "error": "ה-Historian ריק, ולכן אין נתונים של אתר A."}
    return {"available": True, "start": datetime.fromisoformat(m["start"]), "as_of": datetime.fromisoformat(as_of),
            "clock": m.get("clock"), "sea_source": m.get("sea_source")}


# ---------------------------------------------------------------- site A, through the existing tools
def site_a(days: int = WINDOW_DAYS) -> dict:
    def call(name: str, args: dict):
        return tools.call(name, args, caller=CALLER)

    c = plant_clock()
    if not c["available"]:
        return {"available": False, "error": c["error"]}
    try:
        st = call("plant_status", {})
        ps = call("production_summary", {"days": days})
        an = call("anomalies", {"days": days})
        fc = {t: call("fouling_forecast", {"train": t}) for t in ("A", "B")}
        pc = call("permit_check", {"days": days})
    except PermissionError:
        return {"available": False, "error": "למסך אין הרשאה לכלים של אתר A."}
    except (FileNotFoundError, ValueError, KeyError, sqlite3.Error):
        return {"available": False, "error": NO_HISTORIAN}
    kinds = sorted({(f.get("train"), f.get("kind")) for f in an.get("findings", [])})
    due = sorted((f["cip_due"], t) for t, f in fc.items() if f.get("cip_due"))
    worst = max(pc.get("trains", []), key=lambda x: x["pct_of_limit"], default=None)
    # production_summary sums the last `days` days; a shorter history holds fewer, so divide by what is there
    have_days = min(float(days), ((c["as_of"] - c["start"]).total_seconds() / 3600 + 1) / 24)
    return {
        "available": True, "as_of": st.get("as_of"), "days_present": round(have_days, 2),
        "kpis": {
            "volume_m3_per_day": round(ps["production_m3"] / have_days) if ps.get("production_m3") is not None else None,
            "kwh_per_m3": ps.get("sec_kwh_m3"),
            "permit_pct": worst["pct_of_limit"] if worst else None,
            "open_findings": len(kinds),
        },
        "permit": ({"train": worst["train"], "pct_of_limit": worst["pct_of_limit"], "status": worst["status"],
                    "status_he": A_STATUS_HE.get(worst["status"], worst["status"]),
                    "stat_he": f"מוליכות התמלחת, ממוצע 24 שעות הפעולה האחרונות, קו {worst['train']}"} if worst else None),
        "details": {
            "availability_pct": ps.get("availability_pct"), "energy_kwh": ps.get("energy_kwh"),
            "trains": [{"train": t["train"], "status": t["status"], "perm_flow_m3h": t.get("perm_flow_m3h"),
                        "sec_kwh_m3": t.get("sec_kwh_m3")} for t in st.get("trains", [])],
            "findings": [{"train": f.get("train"), "kind": f.get("kind"), "title": f.get("title"), "severity": f.get("severity")}
                         for f in an.get("findings", [])],
            "next_cip": [{"train": t, "date": d} for d, t in due],
            "permit_param": "מוליכות התמלחת", "permit_status": pc.get("status"),
        },
        "next": (f"ניקוי CIP צפוי בקו {due[0][1]} ב-{wwtp.dm(due[0][0])}" if due else "אין מועד ניקוי צפוי בחלון"),
        "sources": ["plant_status", "production_summary", "anomalies", "fouling_forecast", "permit_check"],
    }


# ---------------------------------------------------------------- site B, the teaching model
@lru_cache(maxsize=8)
def _wwtp(start: datetime, as_of: datetime, planted: bool = True) -> tuple[list[dict], dict]:
    """Pure function of the clock: cached by (start, as_of), so a page load does not recompute it."""
    rows = wwtp.series(as_of, WINDOW_DAYS * 24, SEED, start, planted)
    an = wwtp.analyse(rows, registry()["wwtp_permit"], SEED, start, planted)
    return rows, an


def _clock_or_now() -> dict:
    c = plant_clock()
    if c["available"]:
        return c
    now = datetime.now().replace(minute=0, second=0, microsecond=0) - timedelta(days=config.LIVE_HEADROOM_DAYS)
    return {"available": False, "error": c["error"], "start": now - timedelta(days=config.HISTORY_DAYS), "as_of": now,
            "clock": None}


CLOCK_FALLBACK_HE = "אין Historian, ולכן אתר B רץ לפי שעון המחשב ולא לפי שעון המתקן."
B_STATUS_HE = {"ok": "תקין", "near": "קרוב לגבול", "breach": "מעל הגבול"}


def site_b() -> dict:
    c = _clock_or_now()
    rows, an = _wwtp(c["start"], c["as_of"])
    k = an["kpis"]
    nh4 = an["permit"][0]
    return {
        "available": True, "as_of": c["as_of"].isoformat(timespec="minutes"), "clock_from_historian": c["available"],
        "clock_note": None if c["available"] else CLOCK_FALLBACK_HE,
        "name": wwtp.SITE_NAME, "design": {"flow_m3_per_day": wwtp.DESIGN_Q_M3D, "nh4_in_mgl": wwtp.NH4_IN_AVG,
                                            "cod_in_mgl": wwtp.COD_IN_AVG, "aeration_m3": wwtp.V_AER},
        "kpis": {"volume_m3_per_day": k["treated_m3_per_day"], "kwh_per_m3": k["kwh_per_m3"],
                 "permit_pct": nh4["pct_of_limit"], "open_findings": len(an["findings"])},
        "permit": {"pct_of_limit": nh4["pct_of_limit"], "status": nh4["status"], "status_he": B_STATUS_HE[nh4["status"]],
                   "stat_he": f"NH4-N ביציאה, השיא השעתי ב-{WINDOW_DAYS} הימים האחרונים"},
        "details": {"aeration_share_pct": k["aeration_share_pct"], "aeration_kwh_per_kg_nh4": k["aeration_kwh_per_kg_nh4"],
                    "findings": [{"kind": f["kind"], "title": f["title"], "severity": f["severity"]} for f in an["findings"]],
                    "permit_param": "NH4-N ביציאה"},
        "next": (an["recommendation"]["title"] if an["recommendation"] else "אין המלצה פתוחה"),
        "note": wwtp.MODEL_NOTE,
    }


def wwtp_detail() -> dict:
    """Everything the site B section of the screen shows: KPIs, findings, permit, recommendation, chart series."""
    c = _clock_or_now()
    rows, an = _wwtp(c["start"], c["as_of"])
    keep = ("ts", "inflow_m3h", "rain_m3h", "do_mgl", "do_setpoint_mgl", "air_nm3h", "blower_kw", "nh4_out_mgl",
            "tss_out_mgl", "mlss_mgl", "n_load_seen_kgh")
    oa = an["overaeration"]
    return {
        "site": "B", "name": wwtp.SITE_NAME, "simulated": True, "as_of": c["as_of"].isoformat(timespec="minutes"),
        "clock": c.get("clock"), "window_days": WINDOW_DAYS, "clock_from_historian": c["available"],
        "clock_note": None if c["available"] else CLOCK_FALLBACK_HE,
        "kpis": an["kpis"], "findings": an["findings"], "permit": an["permit"], "recommendation": an["recommendation"],
        "permit_ref": registry()["wwtp_permit"], "tariff": an["tariff"],
        "do_band": list(wwtp.DO_BAND), "q_avg_m3h": wwtp.Q_AVG, "rain_flag": wwtp.RAIN_FLAG, "rain_note": wwtp.RAIN_NOTE,
        "rain_events": [t.isoformat(timespec="minutes") for t in
                        wwtp.rain_starts(c["as_of"] - timedelta(hours=WINDOW_DAYS * 24 - 1), c["as_of"], c["start"])],
        "overaeration": {"hours": len(oa["hours"]), "hours_label": oa.get("label", ""),
                         "high_setpoint_hours": wwtp.hours_label(oa.get("high_setpoint_hours", [])),
                         "do_above_mgl": wwtp.DO_BAND[1] + wwtp.OVERAIR_DO_MARGIN,
                         "load_below_pct": int(wwtp.OVERAIR_LOAD_RATIO * 100)},
        "series": [{k: r[k] for k in keep} for r in rows],
        "model": {
            "note": wwtp.MODEL_NOTE,
            "design": {"flow_m3_per_day": wwtp.DESIGN_Q_M3D, "flow_m3_per_h": wwtp.Q_AVG, "nh4_in_mgl": wwtp.NH4_IN_AVG,
                       "cod_in_mgl": wwtp.COD_IN_AVG, "aeration_m3": wwtp.V_AER, "air_min_nm3h": wwtp.AIR_MIN,
                       "air_max_nm3h": wwtp.AIR_MAX, "kwh_per_nm3": wwtp.E_BLOWER},
            "equations": [
                "ספיקה = ספיקה ממוצעת × פרופיל יומי + מי גשם",
                "קיבולת ניטריפיקציה = 135 × DO / (0.5 + DO) ק\"ג N לשעה",
                "NH4 ביציאה = 0.5 × u / (1 − u), כש-u = העומס / הקיבולת, ואז השהיה של האגן (קבוע זמן 3 שעות)",
                "צריכת חמצן = 0.45 × COD שהוסר + 4.57 × NH4-N שהוסר + נשימה עצמית של הבוצה",
                "אוויר = צריכת החמצן / (0.0469 × (8.5 − DO) / 8.5), בתוך טווח המפוחים 8,000-25,000 Nm³/h",
                "הספק מפוחים = 0.021 kWh ל-Nm³ × אוויר",
            ],
            "limits": ["בלי השפעת טמפרטורה, שבמתקן אמיתי היא הגורם הגדול בניטריפיקציה",
                       "בלי גיל בוצה, דה-ניטריפיקציה וזרחן", "אגן אחד, ו-DO במצב יציב בכל שעה",
                       "גורם מעבר חמצן אחד לכל האגן", "לא מכויל לשום מתקן: כיוונים וסדרי גודל, לא תכנון"],
        },
    }


# ---------------------------------------------------------------- the whole picture
def overview() -> dict:
    reg = registry()
    c = plant_clock()
    a, b = site_a(), site_b()
    meta_by = {s["id"]: s for s in reg["sites"]}
    cards = []
    for sid, data, name in (("A", a, config.PLANT_NAME), ("B", b, wwtp.SITE_NAME), ("C", None, meta_by["C"].get("name"))):
        m = meta_by[sid]
        data_he = m["data_he"]
        if sid == "A" and c.get("available"):
            data_he = f"{data_he}, {SEA_HE.get(c.get('sea_source'), 'מקור נתוני הים לא ידוע')}"
        card = {"id": sid, "name": name, "type_he": m["type_he"], "data": m["data"], "data_he": data_he,
                "status_he": STATUS_HE[m["data"]], "links": m.get("links", [])}
        if sid == "C":
            card |= {"available": False, "kpis": None, "needs": m["needs"]}
        else:
            card |= {"available": data.get("available", False), "kpis": data.get("kpis"), "next": data.get("next"),
                     "details": data.get("details"), "error": data.get("error"), "permit": data.get("permit"),
                     "clock_note": data.get("clock_note")}
        cards.append(card)
    ka, kb = (a.get("kpis") or {}), (b.get("kpis") or {})
    pa, pb = (a.get("permit") or {}), (b.get("permit") or {})
    compare = [
        {"key": "volume_m3_per_day", "label": "נפח ליום", "unit": "m³/d", "a": ka.get("volume_m3_per_day"),
         "b": kb.get("volume_m3_per_day"), "note": "A: מים מותפלים שהופקו. B: שפכים שטופלו"},
        {"key": "kwh_per_m3", "label": "אנרגיה לקוב", "unit": "kWh/m³", "a": ka.get("kwh_per_m3"), "b": kb.get("kwh_per_m3"),
         "note": "A: מקטע ה-RO בלבד. B: כל המתקן. תהליכים שונים, ולכן משווים כל אתר ליעד שלו ולא זה לזה"},
        # the two permit cells are different statistics of different parameters: each cell says which, and carries
        # its own status (site A's from the permit_check tool itself, not recomputed here)
        {"key": "permit_pct", "label": "מול ההיתר", "unit": "% מהגבול", "a": ka.get("permit_pct"), "b": kb.get("permit_pct"),
         "a_stat": pa.get("stat_he"), "b_stat": pb.get("stat_he"),
         "a_status": pa.get("status"), "a_status_he": pa.get("status_he"),
         "b_status": pb.get("status"), "b_status_he": pb.get("status_he"),
         "note": "לא אותו נתון: A ממוצע של 24 שעות, B שיא של שעה אחת. כל אחד מול ההיתר שלו. שני ההיתרים לדוגמה"},
        {"key": "open_findings", "label": "ממצאים פתוחים", "unit": "", "a": ka.get("open_findings"),
         "b": kb.get("open_findings"), "note": "ממצאים מבוססי כללים. כל אחד דורש אדם"},
    ]
    infra = [r | {"status_he": STATUS_HE[r["status"]]} for r in reg["infrastructure"]]
    reco = wwtp_detail()["recommendation"] if b.get("available") else None
    return {
        "as_of": a.get("as_of") or b.get("as_of"), "clock": c.get("clock"), "window_days": WINDOW_DAYS,
        "clock_note": b.get("clock_note"),
        "sites": cards, "compare": compare, "infrastructure": infra, "record_schema": reg["record_schema"],
        "counts": {"sites": len(cards), "with_data": sum(1 for x in cards if x.get("available")),
                   "streams": len(infra), "by_status": {k: sum(1 for r in infra if r["status"] == k) for k in STATUS_HE}},
        "saving": (reco or {}).get("saving"),
        "note": "אתר A ואתר B מדומים. אתר C לא מחובר ואין לו מספרים. שום נתון כאן לא מתאר מתקן אמיתי.",
    }


# ---------------------------------------------------------------- the request that goes to a person
def proposal() -> dict | None:
    """The approvals-center request for the night DO setpoint of site B, or None when there is no finding."""
    d = wwtp_detail()
    rc = d["recommendation"]
    if not rc:
        return None
    s, rk = rc["saving"], rc["effluent_risk"]
    f = next(x for x in d["findings"] if x["kind"] == "night_overaeration")
    money = (f"כ-₪{s['ils_per_year']:,.0f} בשנה לפי התעריף הרשמי (הערכה)" if s.get("ils_per_year") is not None
             else "בלי סכום בשקלים: קובץ התעריף לא נמצא")
    request = (f"{rc['title']} באגן האוורור של אתר B (מתקן מדומה). רק בשעות האלה: בשאר שעות הלילה העומס עדיין גבוה, "
               "והן לא חלק מהבקשה. "
               f"חיסכון משוער: כ-{s['kwh_per_year']:,.0f} kWh בשנה, {money}. "
               "השינוי נעשה ב-SCADA של האתר בידי מהנדס התהליך. ה-Hub לא שולח דבר למערכת הבקרה.")
    evidence = [f["evidence"],
                f"מודל ההדרכה הריץ את אותו חלון עם השינוי, רק בשעות {s['hours_label']}: "
                f"{s['saved_kwh_window']:,} kWh פחות ב-{s['nights']} לילות, כ-{s['kwh_per_night']:,} kWh ללילה",
                f"NH4-N ביציאה בשעות האלה ובשבע השעות שאחריהן, לפי אותה הרצה: עכשיו עד {rk['night_nh4_max_now']} mg/L, "
                f"אחרי השינוי עד {rk['night_nh4_max_after']} mg/L, {rk['after_pct_of_limit']}% מהגבול "
                f"של {rk['limit']:.0f} mg/L (היתר לדוגמה)",
                "לא לבצע אם: " + "; ".join(rc["do_not_if"]),
                s["tariff_note"]]
    if rc.get("why_not"):
        evidence.insert(1, rc["why_not"])
    return {"kind": "setpoint", "title": f"אתר B (מדומה): {rc['title']}", "request": request, "evidence": evidence,
            "risk": "נמוך" if rk["after_pct_of_limit"] < 30 else "בינוני",
            "affected": ["אתר B · אגן האוורור", "מפוחים", "NH4-N ביציאה"],
            "action": "אחרי אישור: מהנדס התהליך משנה את נקודת העבודה ב-SCADA בעצמו ועוקב שלושה לילות. ה-Hub לא שולח דבר למערכת הבקרה",
            "ref": PROPOSAL_REF, "saving": s, "effluent_risk": rk}
