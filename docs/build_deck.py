"""Training deck for the AI Intelligence Hub (PowerPoint, Hebrew RTL, 16:9).

  python docs/build_figures.py   (once: diagrams and reduced screenshots)
  python docs/build_deck.py      ->  docs/מצגת_הדרכה_Plant_Copilot.pptx

Same visual style as before (dark background, cyan bar on the right). Slides follow the user guide.
"""

from __future__ import annotations

import sys
from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.oxml.ns import qn
from pptx.util import Inches, Pt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from hub_content import FIG, SCREENS, V, check_labels, load, shot  # noqa: E402

BG = RGBColor(0x0A, 0x11, 0x16)
PANEL = RGBColor(0x14, 0x21, 0x2A)
INK = RGBColor(0xDC, 0xE8, 0xEE)
MUTED = RGBColor(0x7F, 0x97, 0xA3)
CYAN = RGBColor(0x3F, 0xC8, 0xD4)
AMBER = RGBColor(0xE7, 0xA9, 0x4B)
RED = RGBColor(0xEF, 0x6B, 0x6B)
GREEN = RGBColor(0x5C, 0xC9, 0x8A)
FONT = "Arial"

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
W, H = prs.slide_width, prs.slide_height
BLANK = prs.slide_layouts[6]
RES = load("evals/results.json")


def _rtl(p):
    pPr = p._p.get_or_add_pPr()
    pPr.set("rtl", "1")
    pPr.set("algn", "r")


def text(slide, x, y, w, h, lines, size=20, color=INK, bold=False, align_right=True):
    tb = slide.shapes.add_textbox(x, y, w, h)
    tf = tb.text_frame
    tf.word_wrap = True
    for i, ln in enumerate(lines if isinstance(lines, list) else [lines]):
        p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        if isinstance(ln, tuple):
            ln, sz, col, b = ln
        else:
            sz, col, b = size, color, bold
        r = p.add_run()
        r.text = ln
        r.font.size = Pt(sz); r.font.color.rgb = col; r.font.bold = b; r.font.name = FONT
        rPr = r._r.get_or_add_rPr(); rPr.set("lang", "he-IL")
        for tag in ("a:latin", "a:cs"):
            el = rPr.makeelement(qn(tag), {"typeface": FONT}); rPr.append(el)
        if align_right:
            _rtl(p)
        p.space_after = Pt(8)
    return tb


def slide(title, kicker=None):
    s = prs.slides.add_slide(BLANK)
    s.background.fill.solid(); s.background.fill.fore_color.rgb = BG
    bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, W - Inches(0.18), 0, Inches(0.18), H)
    bar.fill.solid(); bar.fill.fore_color.rgb = CYAN; bar.line.fill.background()
    if kicker:
        text(s, Inches(0.6), Inches(0.35), W - Inches(1.4), Inches(0.4), kicker, 14, CYAN)
    text(s, Inches(0.6), Inches(0.7), W - Inches(1.4), Inches(1.0), title, 34, INK, True)
    return s


def card(s, x, y, w, h, head, body, accent=CYAN, size=15):
    r = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    r.fill.solid(); r.fill.fore_color.rgb = PANEL; r.line.color.rgb = accent; r.line.width = Pt(1.25)
    r.adjustments[0] = 0.06
    text(s, x + Inches(0.2), y + Inches(0.15), w - Inches(0.4), h - Inches(0.3),
         [(head, 20, accent, True)] + [(b, size, INK, False) for b in body])


def picture(s, path, x, y, w=None, h=None):
    if path and Path(path).exists():
        pic = s.shapes.add_picture(str(path), x, y, width=w, height=h)
        pic.line.color.rgb = RGBColor(0x2A, 0x3B, 0x46); pic.line.width = Pt(1)
        return pic
    return None


def shot_slide(title, kicker, key, bullets, note=None):
    """Screenshot on the left, the steps on the right (RTL reading starts at the right)."""
    s = slide(title, kicker)
    picture(s, shot(key), Inches(0.6), Inches(1.95), w=Inches(7.6))
    text(s, Inches(8.45), Inches(1.95), Inches(4.4), Inches(4.9), [(b, 15, INK, False) for b in bullets])
    if note:
        text(s, Inches(0.6), Inches(6.6), W - Inches(1.4), Inches(0.5), note, 13, MUTED)
    return s


# 1 title
s = slide("AI Intelligence Hub", "הדרכת משתמשים · מתקן התפלה מדומה, נתונים סינתטיים")
text(s, Inches(0.6), Inches(1.9), W - Inches(1.4), Inches(2.4), [
    (f"מרכז AI אחד ל-{len(SCREENS)} מסכים: החלטות תפעול, מסמכים הנדסיים, רכש, משפטי, אוטומציות, ממשל ומדידת ערך.", 24, INK, False),
    ("ה-AI קורא, מחשב דרך כלים ומציע. אדם מחליט.", 24, CYAN, True)])
picture(s, shot("executive"), Inches(3.4), Inches(4.0), h=Inches(3.0))
text(s, Inches(0.6), Inches(6.7), Inches(2.6), Inches(0.5), "45 דקות · כל התפקידים", 14, MUTED)

# 2 three rules
s = slide("שלושה כללים של אמון", "לפני שמתחילים")
for i, (h, b) in enumerate([("כל מספר מהנתונים", ["המודל לא מחשב מספרים.", "הוא בוחר כלי ומסביר."]),
                            ("כל תשובה עם מקור", ["מסמך ועמוד לכל טענה.", "אין מקור? לא פועלים. פונים למהנדס."]),
                            ("כל פעולה עם אישור", ["ה-AI מציע, מהנדס אחר מאשר.", "מי שהציע לא מאשר. הכול ביומן החתום."])]):
    card(s, Inches(8.85) - i * Inches(4.15), Inches(2.1), Inches(3.9), Inches(3.6), h, b, [CYAN, AMBER, RED][i], 17)

# 3 first sign-in
s = slide("כניסה ראשונה", "משתמשי ההדגמה")
card(s, Inches(6.9), Inches(1.95), Inches(5.7), Inches(4.6), "משתמשים", [
    "נועה 4444: צופה. קוראת בלבד", "דנה 1111: מפעילה. מציעה ובוחרת", "יוסי 3333: מהנדס. מאשר, לא את שלו", "איליה 2222: מהנדס",
    "החלפת משתמש: \"החלף\" בתחתית הניווט"], CYAN, 16)
card(s, Inches(0.6), Inches(1.95), Inches(6.0), Inches(4.6), "בכותרת העליונה", [
    "\"מצב הדגמה לראיון\": 90 שניות, 3 או 5 דקות", "פעמון \"התראות\": מה מחכה לך", "סימן שאלה: \"סיור מודרך\"",
    "\"השבתת AI\": עוצר את העוזר והסוכנים", "\"+24 שעות\": כלי הדגמה, יממה קדימה"], AMBER, 16)
text(s, Inches(0.6), Inches(6.7), W - Inches(1.4), Inches(0.5), "בארגון אמיתי הכניסה דרך ה-SSO של החברה. אחרי 5 ניסיונות שגויים המשתמש ננעל ל-5 דקות.", 13, MUTED)

# 4 screen map by role
s = slide(f"{len(SCREENS)} מסכים, לפי תפקיד", "מפה")
groups = [("מנהל וכספים", ["exec", "sites", "decisions", "roi", "finance", "adopt", "portfolio", "roadmap"], CYAN),
          ("תפעול ואחזקה", ["ops", "optim", "twin", "maint", "chem", "byod", "eng", "approvals"], AMBER),
          ("הנדסה, רכש ומשפטי", ["engbom", "proc", "legal", "kb"], GREEN),
          ("מוביל AI ואבטחה", ["agents", "auto", "aitools", "gov", "datasec", "settings"], RED)]
for i, (g, ids, col) in enumerate(groups):
    card(s, Inches(9.75) - i * Inches(3.05), Inches(1.95), Inches(2.9), Inches(4.7), g, [V[x] for x in ids], col, 13)

# 5 decisions
s = slide("מרכז קבלת החלטות", V["decisions"])
picture(s, FIG / "decision_dark.png", Inches(1.6), Inches(1.85), w=Inches(10.6))
text(s, Inches(0.6), Inches(4.85), W - Inches(1.4), Inches(2.2), [
    ("כל מה שמחכה לאדם במקום אחד: החלטות משאבה וניקוי, בקשות אישור, המלצת רכש והצעות אוטומציה. ממוין לפי דחיפות.", 17, INK, False),
    ("בשלב האחרון: \"אני מחליט על האפשרות הזו\" בהחלטת תפעול, או \"אישור\" / \"החזרה לבדיקה\" / \"דחייה\" בבקשה.", 17, INK, False),
    ("מותר לבחור אפשרות שאינה המומלצת. ההחלטה שלך, והיא נרשמת ביומן החתום.", 17, CYAN, True)])

# 6 operations
shot_slide("החלטות תפעול ואנרגיה", V["ops"], "operations", [
    "\"החלטות שמחכות לך\": שתיים או שלוש אפשרויות, עם ייצור שאבד, עלות ומה קורה אם מחכים",
    "\"בחר\" רושם את הבחירה. תיקון או ניקוי הופכים להצעת הזמנה",
    "סליידר \"מה אם\" מזיז את מועד הניקוי ומראה חפיפה עם הקו השני",
    "\"מחשבון אנרגיה\": משנים ספיקה, שעות, אנרגיה סגולית, יעד ומחיר, והתוצאה מתעדכנת",
    "\"חזרה לנתוני המתקן\" מחזיר את ברירת המחדל"], "המספרים מחושבים בשרת. סכומי כסף לפי תעריף לדוגמה.")

# 7 approvals
s = slide("אדם מחליט", V["approvals"])
picture(s, FIG / "approval_dark.png", Inches(0.6), Inches(1.95), w=Inches(7.4))
text(s, Inches(8.3), Inches(1.95), Inches(4.55), Inches(4.9), [
    ("סוגים: הזמנת עבודה, המלצת ספק, עדכון מסמך, הצעת אוטומציה", 15, INK, False),
    ("בכל בקשה: מי הציע, סיכון, ראיות, ובדיקות \"סוכן מבקר\"", 15, INK, False),
    ("\"אישור\", \"דחייה\" או \"החזרה לבדיקה\": מהנדס בלבד, לא מי שהציע", 15, INK, False),
    ("\"הוספת הערה\": מפעיל ומעלה", 15, INK, False),
    ("\"שיעור דחייה\" הוא מדד אמון ב-AI", 15, CYAN, True)])

# 8 engineering copilot
shot_slide("שאלה על מסמך, עם עמוד", V["eng"], "engineering", [
    "1. שאלה מוכנה, למשל \"מהן דרישות הבדיקה של משאבה P-101?\", או שאלה משלכם ו\"שאל\"",
    "2. מתחת לתשובה, ברשימת \"מקורות\", לוחצים על מקור",
    "3. העמוד נפתח במציג. \"הקודם\" ו\"הבא\" בין העמודים",
    "אין מקור מספיק? המערכת אומרת שלא מצאה",
    "מסמך חסוי: רק מהנדס. הסינון לפני החיפוש"])

# 9 maintenance and procurement
s = slide("אחזקה ורכש", f"{V['maint']} · {V['proc']}")
picture(s, shot("maintenance"), Inches(6.85), Inches(1.95), w=Inches(5.95))
picture(s, shot("procurement"), Inches(0.6), Inches(1.95), w=Inches(5.95))
text(s, Inches(6.85), Inches(5.45), Inches(5.95), Inches(1.6), [
    ("חמישה אותות מול קו בסיס. \"פתח טיוטה לאישור מהנדס\" שולח בקשת בדיקה, לא פקודה לציוד.", 14, INK, False)])
text(s, Inches(0.6), Inches(5.45), Inches(5.95), Inches(1.6), [
    ("הצעה עם פער קריטי נחסמת גם אם היא הזולה. \"בקש אישור במרכז האישורים\" שולח המלצה. אין הזמנה ואין פנייה לספק.", 14, INK, False)])

# 10 agents and automations
s = slide("סוכנים ואוטומציות", f"{V['agents']} · {V['auto']}")
picture(s, FIG / "agents_dark.png", Inches(4.9), Inches(1.95), w=Inches(7.95))
text(s, Inches(0.6), Inches(1.95), Inches(4.1), Inches(4.9), [
    ("שלושה סוכנים לפי שעון המתקן: תדריך ב-06:00, הזמנות כל 6 שעות, מבקר על כל הזמנה", 14, INK, False),
    ("\"הפעל עכשיו\" מריץ סוכן מול העיניים", 14, INK, False),
    ("גלאי צווארי בקבוק מדרג את צעדי התהליך", 14, INK, False),
    ("\"הצע אוטומציה\" פותח בקשה במרכז האישורים. שום דבר לא מופעל", 14, CYAN, True)])

# 11 governance and data security
s = slide("ממשל ואבטחת מידע", f"{V['gov']} · {V['datasec']}")
picture(s, shot("governance"), Inches(0.6), Inches(1.95), w=Inches(7.6))
text(s, Inches(8.45), Inches(1.95), Inches(4.4), Inches(4.9), [
    ("יומן ביקורת: סינון \"עוזר\", \"סוכנים\", \"אנשים\", \"מסמכים\", \"הגנות\", \"כניסות\". לחיצה על שורה מראה את ה-hash", 14, INK, False),
    ("מאגרי המידע של החברה: בעלים, סיווג, הרשאה, מי קורא, מידע אישי ומצב", 14, INK, False),
    ("\"בקרות אבטחה\" מחושבות עכשיו מהמערכת הרצה, לא מוצהרות", 14, INK, False),
    ("אין נתיב כתיבה לבקרה. הכלי היחיד שכותב רק מציע", 14, CYAN, True)])

# 12 value and portfolio
s = slide("ערך ותיק יוזמות", f"{V['roi']} · {V['portfolio']}")
picture(s, shot("business"), Inches(6.85), Inches(1.95), w=Inches(5.95))
picture(s, shot("innovation"), Inches(0.6), Inches(1.95), w=Inches(5.95))
text(s, Inches(6.85), Inches(5.45), Inches(5.95), Inches(1.6), [
    ("מזיזים סליידר, והתוצאה ושלושת התרחישים מתעדכנים. שעות שמתפנות הן קיבולת, לא כסף בקופה.", 14, INK, False)])
text(s, Inches(0.6), Inches(5.45), Inches(5.95), Inches(1.6), [
    ("\"הגשת רעיון\" ואז \"הגשה\": הרעיון נכנס עם ציון לפי נוסחה גלויה. מהנדס מעביר שלב.", 14, INK, False)])

# 13 roadmap
s = slide("90 הימים הראשונים", V["roadmap"])
picture(s, FIG / "roadmap_dark.png", Inches(0.6), Inches(2.0), w=W - Inches(1.4))
worst = f"{round(min(RES['pass_rates']) * 100)}%" if RES else "-"
grd = f"{(RES.get('grounding') or {}).get('rate_pct')}%" if RES else "-"
text(s, Inches(0.6), Inches(4.3), W - Inches(1.4), Inches(2.6), [
    ("להבין, להוכיח בשני פיילוטים, ולהרחיב רק מה שעבר שער שנקבע מראש.", 18, INK, False),
    (f"שער יום 60: eval בריצה החלשה ≥ 95% (בהדגמה: {worst}), מספרים מעוגנים בתוצאת כלי ≥ 98% (בהדגמה: {grd}).", 16, INK, False),
    ("שער שלא עבר הוא לא כישלון: עוצרים, משנים או בוחרים מקרה שימוש אחר.", 16, CYAN, True)])

# 14 quiz
s = slide("מבחן קצר", "6 שאלות")
text(s, Inches(0.6), Inches(1.9), W - Inches(1.4), Inches(5), [
    ("1. מי מאשר טיוטת בדיקה שדנה פתחה?", 20, INK, False),
    ("2. תשובה על מסמך בלי מקור: פועלים לפיה?", 20, INK, False),
    ("3. מה קורה כשלוחצים \"הצע אוטומציה\"?", 20, INK, False),
    ("4. איפה רואים כל החלטה שמחכה לאדם, עם אפשרויות ומספרים?", 20, INK, False),
    ("5. איך מוצאים ניסיונות עקיפה שסומנו?", 20, INK, False),
    ("6. מה עושים אם משהו נראה מסוכן?", 20, INK, False),
    ("תשובות במדריך המשתמש, פרק 9", 14, MUTED, False)])

out = HERE / "מצגת_הדרכה_Plant_Copilot.pptx"
prs.save(out)
print("built", out.name, len(prs.slides), "slides")
if check_labels():
    print("WARNING labels not found:", check_labels())
