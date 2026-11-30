"""One-page summary to leave with the interviewers (Hebrew, A4, PDF).

  python docs/build_onepager.py   ->  docs/Plant_Copilot_דף_אחד.pdf

Numbers are read from evals/results.json and evals/backtest.json, so the page
always shows the last measured results, never typed-in ones.
"""

from __future__ import annotations

import html
import json
import subprocess
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
EV = json.loads((ROOT / "evals" / "results.json").read_text(encoding="utf-8"))
BT = json.loads((ROOT / "evals" / "backtest.json").read_text(encoding="utf-8"))
OUT = HERE / "Plant_Copilot_דף_אחד.pdf"
PUBLIC_REPO = "https://github.com/E37dey/plant-copilot"  # the public export (this working repo keeps its own history)


def repo_url() -> str | None:
    try:
        u = subprocess.run(["git", "remote", "get-url", "origin"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    except Exception:
        return None
    if u.startswith("git@github.com:"):
        u = "https://github.com/" + u.split(":", 1)[1]
    return u.removesuffix(".git") or None


e = html.escape
runs = len(EV.get("pass_rates", [EV["pass_rate"]]))
rates = " / ".join(f"{round(x * 100)}%" for x in EV.get("pass_rates", [EV["pass_rate"]]))
b = (BT.get('many_cycles') or BT)['by_train_horizon']['B']
a = (BT.get('many_cycles') or BT)['by_train_horizon']['A']
n_scen = len(EV["results"])
repo = PUBLIC_REPO or repo_url()

M = BT.get("many_cycles") or BT
N_TESTS = (ROOT / "tests" / "test_plant.py").read_text(encoding="utf-8").count("\ndef test_")
BL = json.loads((ROOT / "evals" / "blind_test.json").read_text(encoding="utf-8"))
RT = EV.get("routing", {})
cost_tile = (f"{RT['avg_cost_per_question_usd'] * 100:.1f} סנט", "עלות ממוצעת לשאלה, עם ניתוב: מודל קטן כברירת מחדל, גדול רק כשצריך") \
    if RT.get("avg_cost_per_question_usd") is not None else ("2 עד 9 סנט", "עלות שאלה, נמדדת מהטוקנים. תקרה יומית")
judge = EV.get("judge", {})
TILES = [
    ((f"GO ב-{runs} ריצות", f"{n_scen} תרחישים, כולל תקיפות לפי AgentDojo ו-garak. בדיקות קבועות + שופט נפרד")
     if EV["decision"] == "GO" else
     ('<bdi dir="ltr">' + rates + "</bdi>", f"{n_scen} תרחישים × {runs} ריצות, כולל תקיפות לפי AgentDojo ו-garak. שופט נפרד; מחלוקת בתרחיש קריטי "
             "עוצרת את השער ומסומנת לבדיקת אדם")),
    (f"{BL['detected']}/{BL['runs']}", f"תקלות שהכללים לא נבנו בשבילן, בתוויות מוסתרות, זוהו בגלאי כללי (PyOD). "
                                     f"{BL['false_alarms_per_30_days']} התרעות שווא בחודש. הכללים לבד: {BL['rules_flagged_rate_pct']}%"),
    (f"{b['last_7_days']['mae_days']} ימים", f"טעות החיזוי בשבוע שלפני ניקוי, בקו שמתלכלך מהר. Backtest על {M['cleans_tested']} ניקויים"),
    (f"{a['more_than_14_days_ahead']['mae_days']} ימים", "הטעות כשהניקוי רחוק יותר משבועיים, בקו שמתלכלך לאט. שמיש לתכנון קצר בלבד"),
    cost_tile,
    (f"{N_TESTS} בדיקות", "אוטומטיות, כולל זיוף תפקיד, עריכת יומן חתום, וקריאת היסטוריה ב-OPC UA"),
]

PAGE = f"""<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Assistant:wght@400;600;700;800&family=IBM+Plex+Mono:wght@500&display=swap" rel="stylesheet">
<style>
@page {{ size: A4; margin: 0; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font: 10.4pt/1.42 Assistant, Arial, sans-serif; color: #13232B; }}
.page {{ width: 210mm; height: 297mm; padding: 13mm 14mm 11mm; display: flex; flex-direction: column; gap: 4.2mm; }}
header {{ border-bottom: 2.5px solid #0E7C86; padding-bottom: 3mm; }}
h1 {{ font-size: 21pt; font-weight: 800; margin: 0; letter-spacing: -.2px; }}
h1 span {{ color: #0E7C86; }}
.sub {{ color: #5A6B72; font-size: 10.5pt; margin-top: 1mm; }}
h2 {{ font-size: 11.5pt; font-weight: 800; color: #0E7C86; margin: 0 0 1.4mm; }}
.two {{ display: grid; grid-template-columns: 1fr 1fr; gap: 5mm; }}
.box {{ background: #F3F6F6; border-radius: 3mm; padding: 3.2mm 4mm; }}
p {{ margin: 0; }}
ul {{ margin: 0; padding-inline-start: 4.5mm; }}
li {{ margin-bottom: .6mm; }}
.tiles {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 2.6mm; }}
.tile {{ border: 1px solid #D5E0E2; border-radius: 3mm; padding: 2.6mm 3mm; }}
.tile b {{ display: block; font-size: 14.5pt; font-weight: 800; color: #13232B; }}
.tile span {{ font-size: 8.9pt; color: #5A6B72; line-height: 1.3; display: block; }}
.tile.warn b {{ color: #B5651D; }}
.plan {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 2.6mm; }}
.plan div {{ border-top: 3px solid #0E7C86; padding-top: 1.6mm; font-size: 9.6pt; }}
.plan b {{ display: block; font-size: 10.2pt; }}
.note {{ font-size: 8.8pt; color: #5A6B72; }}
footer {{ margin-top: auto; border-top: 1px solid #D5E0E2; padding-top: 2.4mm; display: flex; justify-content: space-between; gap: 4mm; font-size: 8.8pt; color: #5A6B72; }}
.mono {{ font-family: "IBM Plex Mono", monospace; direction: ltr; unicode-bidi: isolate; }}
</style></head><body><div class="page">
<header>
  <h1>Plant Copilot <span>· עוזר AI לתפעול מתקן התפלה</span></h1>
  <div class="sub">איליה נודלמן · הוכחת היתכנות שבניתי לקראת תפקיד מוביל AI וחדשנות דיגיטלית ב-BlueGen</div>
</header>

<div class="two">
  <div class="box"><h2>הבעיה</h2>
    <p>מהנדס תפעול מבזבז שעות בשבוע על ייצוא נתונים, נרמול ידני וחיפוש בנהלים, כדי להחליט מתי לנקות ממברנות ומה לעשות בחריגה. ההחלטות מגיעות באיחור או לפי תחושה.</p>
    <p class="note" style="margin-top:1.5mm">את הזמן האמיתי מודדים בשבועיים הראשונים, לפני כל החלטה.</p></div>
  <div class="box"><h2>מה הכלי עושה</h2><ul>
    <li>חיזוי מתי כל קו יצטרך ניקוי CIP, מנתונים מתוקנים, עם חלון וביטחון</li>
    <li>זיהוי חריגות: נצילות משאבה, סטיית חיישן, עכירות ביניקה</li>
    <li>שאלות בעברית עם סעיף בנוהל. כל מספר מחושב בקוד, Claude רק בוחר כלי ומסביר</li>
    <li>בשפה של בעל זיכיון: ייצור מול כמות מחייבת, תמלחת מול ההיתר, ועלות תקלה בשקלים (מספרים לדוגמה)</li></ul></div>
</div>

<div><h2>מה נבדק ונמדד</h2><div class="tiles">
  {''.join(f'<div class="tile{" warn" if i == 3 else ""}"><b>{t if t.startswith("<bdi") else e(t)}</b><span>{e(s)}</span></div>' for i, (t, s) in enumerate(TILES))}
</div>
<p class="note" style="margin-top:1.6mm">כל אלה נבדקו על מתקן מדומה. הם מוכיחים שהשיטה לא מכוונת לתקלות שלי, לא ביצועים במתקן אמיתי. את זה מודדים בפיילוט.</p></div>

<div class="two">
  <div class="box"><h2>בקרות (Trusted AI)</h2><ul>
    <li>קריאה בלבד: מסד הנתונים ו-OPC UA דוחים כתיבה. אין נתיב לבקרה</li>
    <li>ה-AI רק מציע הזמנת עבודה. מהנדס אחר מאשר, מי שהציע לא יכול</li>
    <li>יומן ביקורת לכל קריאה, עם שרשרת hash שמגלה עריכה</li>
    <li>עצירת חירום, תקרת עלות יומית, הסתרת שמות עובדים, סינון עקיפה גם בתוך מסמכים</li></ul></div>
  <div class="box"><h2>מה אמיתי ומה מדומה</h2>
    <p>טמפרטורת הים והגלים מול פלמחים אמיתיים, מ-<bdi style="white-space:nowrap">Open-Meteo</bdi>. המתקן, הנתונים התפעוליים, שלוש התקלות, ההצעות והחוזה מדומים. ההתחברות בקוד PIN, וביישום אמיתי SSO.</p>
    <p class="note" style="margin-top:1.5mm">בכוונה מחוץ ל-MVP: חיבור ל-Historian אמיתי, חיפוש וקטורי בנהלים, מעבר שני ובורון.</p></div>
</div>

<div><h2>איך הייתי מתחיל אצלכם: 90 יום</h2><div class="plan">
  <div><b>ימים 1 עד 30: להבין</b>פגישות עם הנדסה, תפעול, רכש, כספים ומשפטי. איפה הולך הזמן, איזה מידע ומערכות יש, ומה כבר נוסה.</div>
  <div><b>ימים 31 עד 60: להוכיח</b>מקרה שימוש אחד שכואב. פיילוט של 6 שבועות בקו אחד, מספיק למחזור ניקוי שלם, עם מדידה לפני ואחרי.</div>
  <div><b>ימים 61 עד 90: להרחיב או לעצור</b>תוצאות להנהלה מול שערים שנקבעו מראש. מדיניות שימוש ואבטחה, ותוכנית לרבעון הבא.</div>
</div></div>

<footer>
  <span>נבנה עם Claude Code (Claude Opus 5.5, MCP, Python). חוברת הטמעה, מדריך משתמש ומצגת הדרכה מצורפים לפרויקט.</span>
  {f'<span class="mono">{e(repo)}</span>' if repo else ''}
</footer>
</div></body></html>"""


def main() -> None:
    src = HERE / "_onepager.html"
    src.write_text(PAGE, encoding="utf-8")
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.goto(src.as_uri())
        pg.wait_for_timeout(1500)
        pg.pdf(path=str(OUT), format="A4", print_background=True, prefer_css_page_size=True)
        pg.set_viewport_size({"width": 794, "height": 1123})
        pg.screenshot(path=str(HERE / "img" / "onepager_preview.png"), full_page=False)
        b.close()
    src.unlink()
    print("saved", OUT)


if __name__ == "__main__":
    main()
