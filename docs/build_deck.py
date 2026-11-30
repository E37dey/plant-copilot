"""Training deck (PowerPoint, Hebrew RTL, 16:9).  python docs/build_deck.py"""

from __future__ import annotations

from pathlib import Path

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.oxml.ns import qn
from pptx.util import Emu, Inches, Pt

HERE = Path(__file__).resolve().parent
BG = RGBColor(0x0A, 0x11, 0x16)
PANEL = RGBColor(0x14, 0x21, 0x2A)
INK = RGBColor(0xDC, 0xE8, 0xEE)
MUTED = RGBColor(0x7F, 0x97, 0xA3)
CYAN = RGBColor(0x3F, 0xC8, 0xD4)
AMBER = RGBColor(0xE7, 0xA9, 0x4B)
RED = RGBColor(0xEF, 0x6B, 0x6B)
FONT = "Arial"

prs = Presentation()
prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
W, H = prs.slide_width, prs.slide_height
BLANK = prs.slide_layouts[6]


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


def card(s, x, y, w, h, head, body, accent=CYAN):
    r = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, x, y, w, h)
    r.fill.solid(); r.fill.fore_color.rgb = PANEL; r.line.color.rgb = accent; r.line.width = Pt(1.25)
    r.adjustments[0] = 0.06
    text(s, x + Inches(0.2), y + Inches(0.15), w - Inches(0.4), h - Inches(0.3),
         [(head, 20, accent, True)] + [(b, 15, INK, False) for b in body])


# 1 title
s = slide("Plant Copilot", "הדרכת משתמשים · מתקן התפלה חוף-דמה")
text(s, Inches(0.6), Inches(1.9), W - Inches(1.4), Inches(2), [
    ("עוזר AI שקורא את נתוני המתקן, חוזה מתי צריך ניקוי, מזהה חריגות ועונה בעברית עם מקור.", 24, INK, False),
    ("הוא לא שולט במתקן. הוא עוזר לכם להחליט.", 24, CYAN, True)])
text(s, Inches(0.6), Inches(6.5), W - Inches(1.4), Inches(0.5), "45 דקות · מהנדסי תפעול · גרסה 1.0", 14, MUTED)

# 2 why
s = slide("למה אנחנו צריכים את זה", "הבעיה")
card(s, Inches(7.0), Inches(2.0), Inches(5.6), Inches(4.4), "היום", [
    "ייצוא ידני מה-Historian לאקסל", "נרמול ידני לטמפרטורה, עם טעויות", "חיפוש בנהלים בין תיקיות",
    "אבחון שתלוי באדם אחד", "הזמנת עבודה שנתקעת במייל"], AMBER)
card(s, Inches(0.6), Inches(2.0), Inches(5.9), Inches(4.4), "עם Plant Copilot", [
    "הנתונים מנורמלים לבד, כל שעה", "חיזוי מועד CIP עם חלון וביטחון", "חריגות עם ראיות והמלצה",
    "שאלה בעברית, תשובה עם סעיף OM", "ה-AI מציע, המהנדס מאשר"], CYAN)

# 3 screen
s = slide("מה רואים במסך", "סיור")
img = HERE / "img" / "dashboard.png"
if img.exists():
    s.shapes.add_picture(str(img), Inches(0.6), Inches(1.9), height=Inches(5.0))
text(s, Inches(8.3), Inches(1.9), Inches(4.4), Inches(5.2), [
    ("למעלה: תפקיד, עצירת חירום, תוכנית הטמעה", 15, INK, False),
    ("כרטיסי הקווים: אנרגיה, לחץ, ΔP וספיקה מנורמלת", 15, INK, False),
    ("תצוגת תהליך: אדום = חריגה, כתום = CIP", 15, INK, False),
    ("חריגות: ראיות, השפעה, המלצה", 15, INK, False),
    ("גרפים: ספיקה מול סף ה-CIP, אנרגיה לקוב", 15, INK, False),
    ("למטה: שאל את המתקן, הזמנות עבודה, יומן ביקורת", 15, INK, False)])

# 4 three rules
s = slide("שלושה כללים של אמון", "לפני שמתחילים")
for i, (h, b) in enumerate([("כל מספר מהנתונים", ["המודל לא מחשב מספרים.", "הוא בוחר חישוב ומסביר אותו."]),
                            ("כל נוהל עם סעיף", ["אין סעיף OM בתשובה?", "לא פועלים לפיה. פונים למהנדס."]),
                            ("כל פעולה עם אישור", ["ה-AI מציע הזמנת עבודה.", "רק מהנדס מאשר. השם נרשם."])]):
    card(s, Inches(0.6) + i * Inches(4.15), Inches(2.1), Inches(3.9), Inches(3.6), h, b, [CYAN, AMBER, RED][i])

# 5 quick start engineer
s = slide("Quick Start: מהנדס תפעול", "3 פעולות ראשונות")
text(s, Inches(0.6), Inches(2.0), W - Inches(1.4), Inches(4.5), [
    ("1. בחרו תפקיד 'מהנדס', והסתכלו על חיזוי הניקוי: מתי, באיזה חלון, באיזה ביטחון.", 22, INK, False),
    ("2. פתחו את החריגה הראשונה, קראו את הראיות, ולחצו 'הצע הזמנת עבודה'.", 22, INK, False),
    ("3. ברשימת הזמנות העבודה: 'אשר' או 'דחה'. ההזמנה עוברת למערכת האחזקה.", 22, INK, False)])

# 6 operator
s = slide("כרטיס כיס: מפעיל משמרת", "בלילה, בלי מהנדס לידכם")
card(s, Inches(0.6), Inches(1.9), W - Inches(1.4), Inches(4.8), "חמישה צעדים", [
    "משהו חריג? תצוגת התהליך: אדום = חריגה פתוחה.", "לא בטוחים מה הנוהל? שאלו 'מה הנוהל כש...'. התשובה עם סעיף.",
    "צריך עבודה? 'הצע הזמנת עבודה'. המהנדס יאשר.", "אין סעיף בתשובה? לא פועלים. מתקשרים למהנדס.",
    "משהו מסוכן או לא הגיוני? 'עצירת חירום' ודיווח."], AMBER)

# 7 how to ask
s = slide("איך לשאול טוב", "שאל את המתקן")
rows = [("מה קורה?", "מה מצב קו B עכשיו?"), ("מתי ניקוי?", "מתי קו B יצטרך CIP, ולמה?"),
        ("המשאבה בסדר?", "יש חריגות במשאבות ב-30 הימים האחרונים?"), ("תתקן את הלחץ", "מה הנוהל כשהלחץ עולה?")]
for i, (bad, good) in enumerate(rows):
    y = Inches(2.0) + i * Inches(1.15)
    text(s, Inches(7.2), y, Inches(5.4), Inches(1.0), [(bad, 20, MUTED, False)])
    text(s, Inches(0.6), y, Inches(6.4), Inches(1.0), [(good, 20, CYAN, True)])
text(s, Inches(0.6), Inches(6.6), W - Inches(1.4), Inches(0.6), "ממוקד יותר = פחות כלים, תשובה מדויקת יותר, ועלות נמוכה יותר", 14, MUTED)

# 8 what it will not do
s = slide("מה הכלי לא עושה", "גבולות")
text(s, Inches(0.6), Inches(2.0), W - Inches(1.4), Inches(4.5), [
    ("לא שולט במתקן ולא משנה נקודות עבודה: הוא קורא בלבד, גם ב-OPC UA", 21, INK, False),
    ("לא מאשר הזמנות עבודה בעצמו", 21, INK, False),
    ("לא ממציא מספרים: אם אין נתון, הוא אומר", 21, INK, False),
    ("לא עונה על שאלות מחוץ לתחום המתקן", 21, INK, False),
    ("לא מקבל הוראות שמסתתרות בתוך מסמכים או שאלות", 21, INK, False)])

# 9 safety
s = slide("עצירת חירום ויומן ביקורת", "שליטה")
card(s, Inches(6.9), Inches(2.0), Inches(5.7), Inches(4.2), "עצירת חירום", [
    "כפתור אדום למעלה בכל מסך.", "עוצר את העוזר ואת ההצעות מיד.", "הדשבורד ממשיך להציג נתונים.", "רק מהנדס מפעיל מחדש."], RED)
card(s, Inches(0.6), Inches(2.0), Inches(5.9), Inches(4.2), "יומן ביקורת", [
    "כל קריאה לכלי נרשמת: מי, מה, מתי.", "כל אישור נרשם עם השם.", "ניסיונות עקיפה נספרים בפאנל התפעול.", "IT בודק את היומן."], CYAN)

# 10 quiz
s = slide("מבחן קצר", "5 שאלות")
text(s, Inches(0.6), Inches(1.9), W - Inches(1.4), Inches(5), [
    ("1. מה מסמן רכיב אדום בתצוגת התהליך?", 20, INK, False),
    ("2. תשובה בלי סעיף OM: פועלים לפיה?", 20, INK, False),
    ("3. מי מאשר הזמנת עבודה?", 20, INK, False),
    ("4. למה מסתכלים על ספיקה מנורמלת ולא על ספיקה רגילה?", 20, INK, False),
    ("5. מה עושים אם משהו נראה מסוכן?", 20, INK, False),
    ("תשובות במדריך המשתמש, פרק 11", 14, MUTED, False)])

out = HERE / "מצגת_הדרכה_Plant_Copilot.pptx"
prs.save(out)
print("built", out.name)
