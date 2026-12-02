"""Figures for the Hub booklet, guide and deck: flow diagrams drawn in HTML (RTL Hebrew renders
correctly in a browser) and saved as PNG, plus reduced copies of the 4K screenshots.

  python docs/build_figures.py   ->  docs/img/hub/*.png, docs/img/hub/shots/*.jpg

Every number in a figure is read from data/implementation.json or from the code's constants
that the booklet quotes; nothing is typed in here as a measurement.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = HERE / "img" / "hub"
SHOTS = ROOT / "artifacts" / "screenshots"
D = json.loads((ROOT / "data" / "implementation.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(ROOT / "src"))
from plant_copilot import automations  # noqa: E402  (read only: the same bottleneck ranking the screen shows)

BN = automations.bottlenecks()

LIGHT = dict(bg="#FFFFFF", panel="#F3F7F8", line="#C9D6DA", ink="#13232B", muted="#5A6B72", acc="#0E6E78",
             soft="#DCEFF0", warn="#B5651D", warnsoft="#FBEBD9", bad="#B03A3A", badsoft="#F8E1E1", ok="#2E7D4F")
DARK = dict(bg="#0A1116", panel="#14212A", line="#2A3B46", ink="#DCE8EE", muted="#7F97A3", acc="#3FC8D4",
            soft="#123038", warn="#E7A94B", warnsoft="#3A2C14", bad="#EF6B6B", badsoft="#3A1A1A", ok="#5CC98A")


def css(t: dict) -> str:
    return f"""
*{{box-sizing:border-box}}
body{{margin:0;background:{t['bg']};color:{t['ink']};font:15px/1.45 Heebo,Arial,sans-serif;direction:rtl}}
.wrap{{padding:22px 26px;display:inline-block}}
h3{{margin:0 0 12px;font-size:17px;color:{t['acc']}}}
.row{{display:flex;align-items:stretch;gap:0}}
.box{{background:{t['panel']};border:1.5px solid {t['line']};border-radius:12px;padding:10px 12px;min-width:120px;text-align:center}}
.box b{{display:block;font-size:15px}}
.box span{{display:block;font-size:12.5px;color:{t['muted']}}}
.box.hl{{border-color:{t['acc']};border-width:2.5px;background:{t['soft']}}}
.box.warn{{border-color:{t['warn']};background:{t['warnsoft']}}}
.box.bad{{border-color:{t['bad']};background:{t['badsoft']}}}
.arr{{display:flex;align-items:center;justify-content:center;width:34px;color:{t['acc']};font-size:22px}}
.arr::before{{content:"\\2190"}}
.down{{text-align:center;color:{t['acc']};font-size:22px;line-height:1.2}}
.note{{margin-top:12px;background:{t['soft']};color:{t['acc']};border-radius:8px;padding:7px 12px;text-align:center;font-size:13.5px}}
.small{{font-size:12.5px;color:{t['muted']}}}
.lane{{border:1.5px dashed {t['line']};border-radius:14px;padding:12px;margin-bottom:10px}}
.lane > .lt{{font-size:13px;font-weight:700;color:{t['muted']};margin-bottom:8px}}
.num{{display:inline-block;min-width:22px;height:22px;border-radius:11px;background:{t['acc']};color:{t['bg']};font-weight:700;font-size:12.5px;line-height:22px;margin-inline-end:6px}}
table{{border-collapse:collapse}}
td{{padding:4px 6px;vertical-align:middle;font-size:13.5px}}
.bar{{height:18px;border-radius:4px;display:inline-block;vertical-align:middle}}
.x{{color:{t['bad']};font-weight:700}}
"""


def page(t: dict, body: str) -> str:
    return (f'<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">'
            f'<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;600;700&display=swap" rel="stylesheet">'
            f'<style>{css(t)}</style></head><body><div class="wrap" id="fig">{body}</div></body></html>')


def flow(nodes, hl=None, warn=None):
    out = []
    for i, (a, b) in enumerate(nodes):
        cls = "hl" if hl is not None and i == hl else "warn" if warn is not None and i == warn else ""
        out.append(f'<div class="box {cls}"><b>{a}</b><span>{b}</span></div>')
        if i < len(nodes) - 1:
            out.append('<div class="arr"></div>')
    return '<div class="row">' + "".join(out) + "</div>"


def fig_approval(t):
    return page(t, "<h3>זרימת האישור האנושי</h3>" + flow([
        ("AI מציע", "סוכן, עוזר או אדם"), ("בדיקת כללים", "סוכן מבקר: כפילות, מספרים, חפיפה לניקוי"),
        ("מרכז אישורים", "בקשה עם ראיות וסיכון"), ("אדם מחליט", "מהנדס שלא הציע"), ("ביצוע", "רק אחרי אישור: מערכת האחזקה")], hl=3)
        + '<div class="row" style="margin-top:10px;gap:10px;justify-content:center">'
          '<div class="box warn"><b>דחייה</b><span>נספרת בשיעור הדחייה</span></div>'
          '<div class="box warn"><b>החזרה לבדיקה</b><span>חוזרת עם הערה</span></div>'
          '<div class="box"><b>הוספת הערה</b><span>מפעיל או מהנדס</span></div></div>'
        + '<div class="note">כל צעד נרשם ביומן ביקורת חתום (HMAC) ומשורשר ב-hash. אישור משנה רשומות הדגמה בלבד, ושום פקודה לא נשלחת לציוד.</div>')


def fig_agents(t):
    lane = lambda title, inner: f'<div class="lane"><div class="lt">{title}</div>{inner}</div>'
    return page(t, "<h3>הסוכנים על שעון המתקן</h3>"
        + lane("כל יום ב-06:00 (זמן המתקן)", flow([
            ("סוכן תדריך משמרת", "קורא: מצב, חריגות, חיזוי ניקוי, היתר"), ("מודל כותב 4 שורות", "רק מהעובדות שהכלים החזירו"),
            ("קוד בודק מספרים", "מספר שלא בעובדות: חזרה לתבנית"), ("פיד הסוכנים", "קריאה בלבד, בלי פעולה")]))
        + lane("כל 6 שעות מתקן", flow([
            ("סוכן הזמנות עבודה", "קורא חריגות"), ("קוד מחליט", "חריגה חמורה שנמשכת יום, ואין הזמנה פתוחה"),
            ("טיוטת הזמנת עבודה", "המודל מנסח נימוק"), ("סוכן מבקר", "קוד בלבד: כפילות, מספרים, חפיפה לניקוי"),
            ("מרכז אישורים", "מהנדס מחליט")], hl=4))
        + '<div class="note">לכל סוכן רשימת כלים סגורה שנאכפת בשרת. רק סוכן הזמנות העבודה יכול להציע, ואף סוכן לא יכול לאשר. השבתת AI עוצרת את כולם.</div>')


def fig_asis(t):
    a = D["as_is"]
    fr = {f["step"]: f for f in a["frictions"]}
    rows = [(s["n"], s["name"], s["exec"], s["wait"], (s["exec"] + s["wait"]) * fr[s["n"]]["pct"] / 100 if s["n"] in fr else 0) for s in a["steps"]]
    mx = max(r[2] + r[3] for r in rows)
    slow = BN["bottleneck"]["n"]
    sc = 420 / mx
    tr = "".join(
        f'<tr><td><span class="num">{n}</span>{nm}</td><td style="width:440px">'
        f'<span class="bar" style="width:{max(2, e * sc):.0f}px;background:{t["acc"]}"></span>'
        f'<span class="bar" style="width:{w * sc:.0f}px;background:{t["warn"]};opacity:.75"></span></td>'
        f'<td class="small" style="white-space:nowrap">{e + w} דק\'{" · חיכוך " + str(round(f)) + " דק\'" if f else ""}</td>'
        f'<td>{"<b style=color:" + t["bad"] + ">צוואר הבקבוק, " + str(BN["bottleneck"]["share_pct"]) + "% מהמחזור</b>" if n == slow else ""}</td></tr>'
        for n, nm, e, w, f in rows)
    tot = sum(r[2] + r[3] for r in rows)
    return page(t, f"<h3>As-Is: זמן לכל צעד בתהליך ההחלטה על חריגה</h3><table>{tr}</table>"
        f'<p class="small">כחול: זמן עבודה. כתום: זמן המתנה. סך הכול {tot} דקות. חיכוך: זמן הצעד כפול אחוז החיכוך שבנתונים. '
        f'המקור: data/implementation.json. הזמנים הם הערכות להדגמה, ובמתקן אמיתי מודדים אותם בשלב ה-Baseline.</p>')


def fig_tobe(t):
    return page(t, "<h3>To-Be: אותו תהליך עם ה-Hub</h3>" + flow([(f'{s["n"]}. {s["ai_mode"]}', s["name"].replace("Plant Copilot", "ה-Hub")) for s in D["to_be"]], hl=len(D["to_be"]) - 1)
        + '<div class="note">L1 קריאה בלבד · L2 המלצה · L3 טיוטה · L4 פעולה רק אחרי אישור אדם</div>')


def fig_decision(t):
    return page(t, "<h3>מרכז קבלת החלטות: שישה צעדים לכל החלטה</h3>" + flow([
        ("1. השאלה", "מה צריך להחליט, ועד מתי"), ("2. האפשרויות", "שתיים או שלוש"), ("3. המספרים", "לכל אפשרות: ייצור שאבד, עלות"),
        ("4. הסיכונים", "מה קורה אם מחכים"), ("5. ההמלצה", "ולמה, מחושב בקוד"), ("6. החלטת אדם", "בחירה עם שם")], hl=5)
        + '<div class="down">&#8595;</div><div class="row" style="justify-content:center"><div class="box hl"><b>יומן ביקורת חתום</b><span>מי החליט, מה נבחר, מתי</span></div></div>'
        + '<div class="note">מקורות ההחלטות: החלטות תפעול (משאבה, ניקוי CIP), בקשות במרכז האישורים, המלצת רכש, והצעות אוטומציה</div>')


def fig_bottleneck(t):
    return page(t, "<h3>גלאי צווארי בקבוק: מהנתונים ועד הצעה</h3>" + flow([
        ("זמני הצעדים", "עבודה והמתנה לכל צעד"), ("נתוני חיכוך", "סוג ואחוז מזמן הצעד"), ("הצעד האיטי", "מחושב בקוד"),
        ("הצע אוטומציה", "כפתור במסך"), ("מרכז אישורים", "בקשה, לא ביצוע"), ("אדם מחליט", "רק אז מתכננים")], hl=5, warn=2)
        + '<div class="note">שום אוטומציה לא רצה בלי אישור. הגלאי מצביע על צעד, ההצעה היא טיוטה, וההחלטה נשארת אצל אדם.</div>')


def fig_arch(t):
    z = lambda title, inner, extra="": f'<div class="lane" style="{extra}"><div class="lt">{title}</div>{inner}</div>'
    return page(t, "<h3>איפה ה-Hub יושב: אזורים לפי IEC 62443</h3><div class=\"row\" style=\"gap:12px;align-items:flex-start\">"
        + z("רשת תפעול (OT)", flow([("PLC ו-SCADA", "שליטה במתקן"), ("Historian", "היסטוריית תגיות")]))
        + '<div class="arr" style="margin-top:44px"></div>'
        + z("רשת ביניים", flow([("עותק לקריאה בלבד", "העתקה בכיוון אחד")]))
        + '<div class="arr" style="margin-top:44px"></div>'
        + z("רשת ארגונית (IT)", '<div class="row" style="gap:8px"><div class="box hl"><b>AI Intelligence Hub</b><span>15 כלים, 14 קוראים ואחד מציע</span></div>'
            '<div class="arr"></div><div class="box"><b>CMMS</b><span>רק אחרי אישור אדם</span></div></div>')
        + '</div><div class="note"><span class="x">&#10007;</span> אין לכלי שום נתיב חזרה ל-SCADA. למודל נשלחים השאלה ותוצאות הכלים, לא מסד הנתונים.</div>')


def fig_roadmap(t):
    ph = [("ימים 1 עד 30", "מיפוי וגיבוש אסטרטגיה"), ("ימים 31 עד 60", "פיתוח ובחינת פיילוטים"), ("ימים 61 עד 90", "הטמעה ותוכנית הרחבה")]
    gs = [("יום 30", "ממשיכים לפיתוח"), ("יום 60", "ממשיכים להטמעה"), ("יום 90", "הנהלה מחליטה על הרחבה")]
    cells = []
    for i, ((d, n), (g, gn)) in enumerate(zip(ph, gs)):
        cells.append(f'<div class="box" style="min-width:210px"><b>{n}</b><span>{d}</span></div><div class="arr"></div>'
                     f'<div class="box warn" style="min-width:150px"><b>שער: {g}</b><span>{gn}</span></div>')
        if i < 2:
            cells.append('<div class="arr"></div>')
    return page(t, "<h3>תוכנית 90 הימים ושערי ההחלטה</h3><div class=\"row\">" + "".join(cells) + "</div>"
        + '<div class="note">שער שלא עבר הוא לא כישלון: עוצרים, משנים או בוחרים מקרה שימוש אחר</div>')


FIGS = {"approval": fig_approval, "agents": fig_agents, "asis": fig_asis, "tobe": fig_tobe, "decision": fig_decision,
        "bottleneck": fig_bottleneck, "arch": fig_arch, "roadmap": fig_roadmap}


def shots() -> list[Path]:
    out = OUT / "shots"
    out.mkdir(parents=True, exist_ok=True)
    done = []
    for f in sorted(SHOTS.glob("*.png")):
        im = Image.open(f).convert("RGB")
        im.thumbnail((1920, 1080))
        p = out / (f.stem + ".jpg")
        im.save(p, quality=84, optimize=True)
        done.append(p)
    return done


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(device_scale_factor=2, viewport={"width": 1600, "height": 900})
        for name, fn in FIGS.items():
            for suffix, theme in (("", LIGHT), ("_dark", DARK)):
                pg.set_content(fn(theme), wait_until="networkidle")
                pg.wait_for_timeout(300)
                pg.locator("#fig").screenshot(path=str(OUT / f"{name}{suffix}.png"))
        b.close()
    print("figures:", len(FIGS) * 2, "shots:", len(shots()))


if __name__ == "__main__":
    main()
