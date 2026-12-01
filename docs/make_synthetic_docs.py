"""Generate the synthetic engineering documents for the document search (RAG) screen.

  python docs/make_synthetic_docs.py   ->  data/docs/*.pdf + data/docs/catalog.json

Run with the global python (it has Playwright); the project venv does not need it.
Every document is fictional: the equipment, the supplier and every number were made up for the demo.
Each page carries the footer "מסמך סינתטי להדגמה, לא מסמך של מתקן אמיתי".

Latin and numeric runs are wrapped in bidi isolates, so the text that PyMuPDF extracts
keeps "4.5 mm/s RMS" in one piece inside Hebrew sentences.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "docs"
NOTICE = "מסמך סינתטי להדגמה, לא מסמך של מתקן אמיתי"

# ---------------------------------------------------------------- documents
# Block types: ("h", text) heading, ("p", text) paragraph, ("en", text) English paragraph,
# ("ul"/"ol", [items]), ("table", header, rows), ("warn", text) a boxed warning.

DS_HPP = {
    "id": "DS-HPP-101", "title": "גיליון נתונים: משאבות לחץ גבוה P-101 ו-P-102",
    "doc_type": "datasheet", "tags": ["P-101", "P-102"], "level": "internal",
    "revision": "C", "date": "2026-03-12", "language": "he+en",
    "pages": [
        [("h", "1. כללי"),
         ("p", "גיליון הנתונים מתאר את שתי משאבות הלחץ הגבוה של המתקן: P-101 מזינה את קו A ו-P-102 מזינה את קו B. "
               "שתי המשאבות זהות. כל משאבה מעלה את לחץ מי הים אחרי הטיפול המקדים ללחץ ההזנה של הממברנות. "
               "ה-ERD מחזיר את רוב האנרגיה מהתרכיז, ולכן ספיקת המשאבה קרובה לספיקת התוצר של הקו."),
         ("table", ["פרמטר", "ערך"], [
             ["סוג משאבה", "רב-דרגתית אופקית, Ring-section, 7 דרגות"],
             ["יצרן", "Fictive Pumps Ltd (יצרן בדיוני)"],
             ["דגם", "FHP 150-7"],
             ["נוזל", "מי ים אחרי טיפול מקדים, TDS עד 41,000 mg/L"],
             ["טמפרטורת נוזל", "15 עד 32 °C"],
             ["ספיקה נקובה (Rated)", "185 m3/h"],
             ["לחץ יניקה נקוב", "2.5 barg"],
             ["לחץ סניקה נקוב", "66.0 barg"],
             ["מהירות סיבוב", "2,980 rpm, דרך VFD"],
             ["נצילות בנקודת העבודה (BEP)", "82.5%"],
             ["חומר גוף ומאיצים", "Super Duplex, UNS S32750"],
             ["אטם מכני", "Cartridge, כפול, Plan 53A"],
         ]),
         ("p", "הנתונים בגיליון הם ערכי תכנון. ערכים שנמדדו בבדיקת הקבלה במפעל מופיעים בסעיף 3.")],
        [("h", "2. Performance curve data / נתוני עקום ביצועים"),
         ("en", "Performance at 2,980 rpm, seawater 1,025 kg/m3, 25 °C. Values are design values of the fictional "
                "FHP 150-7 pump and apply to both P-101 and P-102."),
         ("table", ["Flow [m3/h]", "Differential pressure [bar]", "Efficiency [%]", "Shaft power [kW]", "NPSHr [m]"], [
             ["60", "70.5", "48.0", "245", "3.1"],
             ["100", "69.2", "66.0", "291", "3.8"],
             ["140", "67.0", "77.0", "338", "5.0"],
             ["185 (rated)", "63.5", "82.5", "396", "7.2"],
             ["200", "61.8", "82.0", "419", "8.1"],
             ["220 (max)", "58.9", "79.5", "453", "9.6"],
         ]),
         ("p", "ספיקה מינימלית רציפה: 60 m3/h. מתחת לספיקה הזו יש לפתוח את קו המינימום (Minimum flow line) לבריכה. "
               "ספיקה מרבית: 220 m3/h. אין להפעיל את המשאבה ברציפות מעל 200 m3/h ללא אישור מהנדס."),
         ("h", "NPSH"),
         ("p", "NPSHr בספיקה הנקובה הוא 7.2 m. NPSHa התכנוני ביניקת המשאבה הוא 24 m, כאשר לחץ היניקה 2.5 barg. "
               "המרווח הנדרש בין NPSHa ל-NPSHr הוא לפחות 1.5 m או 30%, הגדול מביניהם. "
               "לחץ יניקה נמוך מ-1.2 barg מפעיל התראה, ולחץ נמוך מ-0.8 barg מפסיק את המשאבה (Trip) כדי למנוע קביטציה.")],
        [("h", "3. Operating limits / מגבלות הפעלה"),
         ("p", "המגבלות בטבלה חלות על P-101 ועל P-102. רעידות נמדדות כמהירות רעידה, mm/s RMS, על בית המיסב, "
               "בשלושה כיוונים, לפי ISO 10816-3 לקבוצה 1 על יסוד קשיח."),
         ("table", ["פרמטר", "תקין", "התראה (Alarm)", "הפסקה (Trip)"], [
             ["רעידות במיסב, mm/s RMS", "עד 2.8", "4.5", "7.1"],
             ["טמפרטורת מיסב, °C", "עד 70", "85", "95"],
             ["טמפרטורת ליפופי מנוע, °C", "עד 110", "130", "140"],
             ["לחץ יניקה, barg", "2.0 עד 3.5", "1.2", "0.8"],
             ["לחץ סניקה, barg", "55 עד 70", "74", "78"],
             ["דליפת אטם מכני, ml/h", "עד 10", "20", "לא רלוונטי"],
         ]),
         ("en", "Vibration limits for P-101 and P-102: up to 2.8 mm/s RMS is acceptable for continuous operation, "
                "4.5 mm/s RMS raises an alarm and requires an inspection by mechanical maintenance within 7 days, "
                "7.1 mm/s RMS trips the pump. Bearing temperature alarm 85 °C, trip 95 °C."),
         ("warn", "אין לאפס הפסקה (Trip) של רעידות או של טמפרטורת מיסב לפני שצוות האחזקה המכנית בדק את המשאבה. "
                  "הפעלה חוזרת אחרי Trip מחייבת אישור מהנדס התפעול.")],
        [("h", "4. מנוע ושמן סיכה"),
         ("table", ["פרמטר", "ערך"], [
             ["הספק מנוע", "500 kW"],
             ["מתח", "6.6 kV, 50 Hz"],
             ["דרגת הגנה", "IP55"],
             ["מחלקת בידוד", "F, עלייה מותרת B"],
             ["שמן סיכה למיסבי המשאבה", "ISO VG 46, מינרלי"],
             ["נפח שמן בכל בית מיסב", "1.8 L"],
             ["החלפת שמן", "כל 4,000 שעות או לפי בדיקת שמן"],
         ]),
         ("p", "מיסב צד ההנעה הוא מיסב גלילי, ומיסב הצד החופשי הוא זוג מיסבים זוויתיים בהרכבה גב אל גב. "
               "החלפת מיסבים מתוכננת כל 16,000 שעות, לפי נוהל האחזקה MP-HPP-01."),
         ("h", "5. בדיקות קבלה במפעל"),
         ("p", "בבדיקת הקבלה (FAT) נמדדו בספיקה של 185 m3/h: לחץ דיפרנציאלי 63.7 bar, נצילות 82.9%, "
               "רעידות 1.6 mm/s RMS ו-NPSHr של 7.0 m. ערכי הבדיקה בתוך הסבולות של ISO 9906 דרגה 2B.")],
    ],
}

SPEC_MEM = {
    "id": "SPEC-MEM-SW440", "title": "מפרט אלמנט ממברנה SWRO בקוטר 8 אינץ', דגם SWX-440",
    "doc_type": "spec", "tags": ["RO-A", "RO-B"], "level": "public",
    "revision": "B", "date": "2025-11-04", "language": "en+he",
    "pages": [
        [("h", "1. Product description / תיאור המוצר"),
         ("en", "SWX-440 is a fictional 8-inch spiral-wound polyamide thin-film composite seawater reverse osmosis "
                "element, made up for this demo. It is installed in both RO trains: 45 pressure vessels per train, "
                "7 elements per vessel, 315 elements per train."),
         ("table", ["Property", "Value"], [
             ["Element diameter", "8 inch (201 mm)"],
             ["Element length", "40 inch (1,016 mm)"],
             ["Active membrane area", "41 m2 (440 ft2)"],
             ["Feed spacer", "28 mil"],
             ["Membrane chemistry", "Polyamide thin-film composite"],
             ["Permeate flow at test conditions", "37.5 m3/d"],
             ["Stabilized salt rejection", "99.80%"],
             ["Minimum salt rejection", "99.65%"],
             ["Boron rejection", "92%"],
         ]),
         ("p", "הממברנה רגישה לכלור חופשי. אסור שמי ההזנה יכילו כלור חופשי, והחומר המחזר (SBS) נדרש לפני משאבת הלחץ הגבוה.")],
        [("h", "2. Test conditions / תנאי בדיקה"),
         ("en", "Permeate flow and salt rejection are measured after 30 minutes of operation with 32,000 mg/L NaCl, "
                "55.2 bar feed pressure, 25 °C, pH 8 and 8% recovery for a single element. Individual element "
                "permeate flow may vary by plus or minus 15%."),
         ("p", "בתנאי ההפעלה של המתקן הספיקה לאלמנט נמוכה יותר מתנאי הבדיקה: השטף התכנוני הוא כ-14 L/m2h, "
               "וההשבה לקו היא 45%. ההשוואה בין קווים נעשית רק על נתונים מנורמלים לפי סעיף OM-2.1 בנוהל ההפעלה."),
         ("h", "3. Operating limits / מגבלות הפעלה"),
         ("table", ["Limit", "Value"], [
             ["Maximum operating pressure", "82.7 bar (1,200 psi)"],
             ["Maximum feed temperature", "45 °C"],
             ["Maximum feed flow per vessel", "17 m3/h"],
             ["Minimum concentrate flow per vessel", "3.4 m3/h"],
             ["Maximum pressure drop per element", "1.0 bar"],
             ["Maximum pressure drop per vessel", "3.4 bar"],
             ["pH range, continuous operation", "2 to 11"],
             ["pH range, short-term cleaning (30 min)", "1 to 13"],
             ["Maximum feed SDI15", "5"],
             ["Maximum feed turbidity", "1 NTU"],
             ["Free chlorine tolerance", "less than 0.1 mg/L"],
             ["Maximum recovery per element", "15%"],
         ])],
        [("h", "4. Cleaning limits / מגבלות ניקוי CIP"),
         ("p", "ניקוי CIP מבוצע לפי נוהל ההפעלה, כאשר הספיקה המנורמלת ירדה ב-10% או שהפרש הלחצים עלה ב-15%. "
               "המגבלות של הממברנה בזמן הניקוי מופיעות בטבלה."),
         ("table", ["פרמטר ניקוי", "מגבלה"], [
             ["pH תמיסה חומצית", "לא פחות מ-1, בטמפרטורה עד 45 °C"],
             ["pH תמיסה בסיסית", "לא יותר מ-13, בטמפרטורה עד 35 °C"],
             ["pH 12 בטמפרטורה מעל 35 °C", "אסור"],
             ["ספיקת ניקוי לכל צנרת לחץ", "6.8 עד 9.1 m3/h"],
             ["לחץ ניקוי מרבי", "4 bar"],
             ["זמן השרייה מרבי בתמיסה בסיסית", "8 שעות"],
         ]),
         ("en", "Cleaning chemicals must be prepared with permeate water, free of chlorine. Never exceed 35 °C at "
                "pH 12 or above: high pH and high temperature together damage the polyamide layer."),
         ("warn", "בסיום הניקוי שוטפים במים מותפלים עד ש-pH התרכיז חוזר לטווח של 6 עד 8, ורק אז מחזירים את הקו לייצור.")],
        [("h", "5. Storage and handling / אחסון"),
         ("en", "New elements are shipped in a 1% sodium metabisulfite solution and must be stored between 5 and "
                "35 °C, out of direct sunlight. Elements that were used must not be allowed to dry out."),
         ("p", "קו שיוצא משירות ליותר מ-48 שעות עובר שימור בתמיסת SBS בריכוז 1%, והתמיסה מוחלפת כל 30 יום. "
               "בשימור יש לבדוק את ה-pH של התמיסה פעם בשבוע: pH מתחת ל-3 מחייב החלפת תמיסה.")],
    ],
}

MP_HPP = {
    "id": "MP-HPP-01", "title": "נוהל אחזקה: משאבות לחץ גבוה P-101 ו-P-102",
    "doc_type": "procedure", "tags": ["P-101", "P-102"], "level": "internal",
    "revision": "4", "date": "2026-06-30", "language": "he",
    "pages": [
        [("h", "1. מטרה ותחולה"),
         ("p", "הנוהל מגדיר את האחזקה המונעת והשבר של משאבות הלחץ הגבוה P-101 ו-P-102: לוח זמנים לבדיקות, "
               "החלפת אטם מכני, החלפת מיסבים ויישור צימוד. הנוהל מיועד לצוות האחזקה המכנית. "
               "שינוי בנקודת העבודה של משאבה אינו חלק מהנוהל ודורש אישור מהנדס."),
         ("h", "2. בטיחות"),
         ("ol", ["לפני כל עבודה פותחים הזמנת עבודה ומקבלים היתר עבודה ממוקד הבקרה.",
                 "נעילה ותיוג (LOTO): מנתקים את המנוע ב-6.6 kV ואת ה-VFD, ונועלים את המפסק.",
                 "סוגרים את מגופי היניקה והסניקה ואת מגוף קו המינימום, ונועלים אותם.",
                 "מורידים את הלחץ במשאבה ל-0 bar דרך שסתום הניקוז, ומוודאים במד לחץ מקומי.",
                 "מוודאים שהמנוע לא מסתובב לפני פתיחת הצימוד."]),
         ("warn", "המשאבה עובדת בלחץ של עד 70 bar. אין לשחרר ברגים של גוף המשאבה או של אוגנים לפני שהלחץ ירד ל-0 bar ונבדק.")],
        [("h", "3. מרווחי בדיקה ואחזקה מונעת"),
         ("table", ["תדירות", "פעולה", "מבצע"], [
             ["יומי", "סיור: דליפות, רעש חריג, טמפרטורת מיסבים מהבקרה", "מפעיל"],
             ["שבועי", "מסלול רעידות: מדידה בשלושה כיוונים על שני בתי המיסבים", "אחזקה מכנית"],
             ["חודשי", "דגימת שמן מבתי המיסבים ובדיקת מפלס", "אחזקה מכנית"],
             ["כל 4,000 שעות", "החלפת שמן ISO VG 46", "אחזקה מכנית"],
             ["כל 8,000 שעות", "בדיקת אטם מכני ובדיקת יישור צימוד", "אחזקה מכנית"],
             ["כל 16,000 שעות", "החלפת מיסבים", "אחזקה מכנית"],
             ["כל 24,000 שעות או 3 שנים", "שיפוץ כללי (Overhaul) במעבדת הספק", "ספק השירות"],
         ]),
         ("p", "תוצאת מדידת רעידות מעל 4.5 mm/s RMS מחייבת פתיחת הזמנת עבודה לבדיקה תוך 7 ימים. "
               "עלייה של יותר מ-25% בין שתי מדידות שבועיות רצופות מחייבת מדידה חוזרת תוך 24 שעות, גם אם הערך מתחת להתראה."),
         ("p", "בדיקת שמן: מים בשמן מעל 500 ppm או מתכות בלאי מעל 100 ppm מחייבים החלפת שמן מיידית ובדיקת המיסבים.")],
        [("h", "4. החלפת אטם מכני"),
         ("ol", ["מבצעים את צעדי הבטיחות בסעיף 2.",
                 "מנקזים את קו ה-Plan 53A ומורידים את לחץ המאגר של נוזל החסימה.",
                 "משחררים את הצימוד ומסמנים את מיקום חצאי הצימוד לפני הפירוק.",
                 "מפרקים את בית המיסב בצד ההנעה ושולפים את מחסנית האטם.",
                 "בודקים את הציר: שחיקה בבית האטם מעל 0.05 mm מחייבת החלפת ציר או שרוול.",
                 "מתקינים מחסנית חדשה עם תפסני ההרכבה במקומם, ומהדקים את אומי הבלוטה לפי טבלת המומנטים.",
                 "מסירים את תפסני ההרכבה רק אחרי הידוק המחסנית לציר.",
                 "ממלאים את המאגר בנוזל חסימה ומעלים את הלחץ ל-2 bar מעל לחץ הסניקה המרבי בבית האטם."]),
         ("p", "אחרי ההרכבה מבצעים יישור צימוד לפי סעיף 6 ובדיקת הפעלה לפי סעיף 7.")],
        [("h", "5. טבלת מומנטי הידוק"),
         ("p", "המומנטים מתייחסים לברגים משומנים בשמן מינרלי קל. ברגים של גוף המשאבה ושל אוגן הסניקה מהדקים בשלושה שלבים, "
               "30%, 70% ו-100% מהמומנט, בסדר הצלבה (Star pattern)."),
         ("table", ["חיבור", "בורג", "מומנט הידוק [Nm]"], [
             ["ברגי צימוד", "M16, 10.9", "250"],
             ["בית מיסב", "M12, 8.8", "85"],
             ["אומי בלוטת אטם מכני", "M10, A4-80", "45"],
             ["אוגן יניקה", "M24, 8.8", "400"],
             ["אוגן סניקה", "M30, B7", "900"],
             ["ברגי עיגון ליסוד", "M30, 8.8", "650"],
             ["ברגי מתיחה של גוף המשאבה (Tie bolts)", "M36, B7", "1,450"],
         ]),
         ("warn", "אין לחזור ולהדק בורג מתיחה של גוף המשאבה בלי לשחרר קודם את כל הסט. הידוק חלקי עלול לעוות את הגוף.")],
        [("h", "6. יישור צימוד"),
         ("p", "היישור מבוצע במכשיר יישור בלייזר, אחרי שהמשאבה והמנוע בטמפרטורת הסביבה. "
               "סבולת היסט מקבילי (Offset): עד 0.05 mm. סבולת זוויתיות: עד 0.05 mm ל-100 mm. "
               "רגל רכה (Soft foot): עד 0.05 mm בכל רגל. מתעדים את ערכי היישור בהזמנת העבודה."),
         ("h", "7. בדיקת הפעלה וקבלה"),
         ("ol", ["מפעילים בספיקה של 100 עד 140 m3/h, דרך קו המינימום, במשך 30 דקות.",
                 "עולים לספיקת העבודה ומפעילים ברציפות 4 שעות.",
                 "קריטריון קבלה: רעידות עד 2.8 mm/s RMS בכל הכיוונים.",
                 "קריטריון קבלה: טמפרטורת מיסבים מתייצבת מתחת ל-70 °C.",
                 "קריטריון קבלה: דליפת אטם מכני עד 10 ml/h."]),
         ("p", "אם קריטריון אחד לא עומד, המשאבה לא חוזרת לשירות. מהנדס התפעול מחליט על המשך הטיפול.")],
    ],
}

OP_ERD = {
    "id": "OP-ERD-PT-02", "title": "נוהל הפעלה: התקן השבת אנרגיה (ERD) וטיפול מקדים",
    "doc_type": "procedure", "tags": ["ERD-A", "ERD-B", "PT", "INTAKE"], "level": "internal",
    "revision": "2", "date": "2026-02-18", "language": "he",
    "pages": [
        [("h", "1. תיאור מערכת ה-ERD"),
         ("p", "בכל קו מותקנים 6 מחליפי לחץ איזובריים מסוג PXF-90 (דגם בדיוני), במקביל. מחליף הלחץ מעביר את הלחץ של "
               "התרכיז אל חלק ממי ההזנה. משאבת בוסטר, P-111 בקו A ו-P-112 בקו B, מעלה את המים שיצאו מה-ERD ללחץ ההזנה של הממברנות."),
         ("table", ["פרמטר", "ערך"], [
             ["מספר יחידות לקו", "6"],
             ["ספיקה מרבית ליחידה", "45 m3/h"],
             ["ספיקה תכנונית ליחידה", "37 m3/h"],
             ["נצילות ERD תכנונית", "95% לפחות"],
             ["ערבוב (עלייה במליחות ההזנה)", "עד 2.5%"],
             ["לחץ כניסה מרבי, צד לחץ גבוה", "82 bar"],
             ["לחץ מינימלי ביציאת צד לחץ נמוך", "1.0 bar"],
         ])],
        [("h", "2. מגבלות הפעלה של ה-ERD"),
         ("ul", ["איזון ספיקות: ההפרש בין ספיקת הכניסה בלחץ גבוה לספיקת היציאה בלחץ נמוך יהיה בתוך 5% לכל כיוון.",
                 "ספיקת סיכה (Leakage) של ה-ERD היא 2% עד 4% מספיקת הכניסה. ספיקת סיכה מעל 6% מעידה על שחיקה.",
                 "לחץ ביציאת צד הלחץ הנמוך מתחת ל-1.0 bar גורם לקביטציה ולשחיקת הרוטור. יש לעצור את הקו.",
                 "ערבוב מעל 2.5% מעלה את המליחות בכניסה לממברנות ואת צריכת האנרגיה. בודקים את איזון הספיקות.",
                 "ירידה של יותר מ-2 נקודות אחוז בנצילות ה-ERD מצדיקה בדיקה, כי היא מעלה את צריכת האנרגיה הסגולית."]),
         ("h", "3. הפעלה (Start-up) של קו"),
         ("ol", ["מוודאים שהטיפול המקדים תקין: SDI15 מתחת ל-3 ועכירות מתחת ל-0.2 NTU אחרי המסננים.",
                 "פותחים את זרימת הלחץ הנמוך דרך ה-ERD ומוודאים ספיקה ב-6 היחידות.",
                 "מפעילים את משאבת הבוסטר בספיקה נמוכה.",
                 "מפעילים את משאבת הלחץ הגבוה (P-101 או P-102) דרך ה-VFD, בעלייה של לא יותר מ-1 bar לשנייה.",
                 "מעלים את ספיקת הבוסטר עד שהספיקות מאוזנות בתוך 5%.",
                 "מוודאים מוליכות תוצר תקינה לפני העברת התוצר למכל המים המותפלים."])],
        [("h", "4. טיפול מקדים: הקרשה וסינון"),
         ("p", "הטיפול המקדים כולל מינון מקריש (כלוריד ברזל), מסנני מדיה כפולה בכוח הכובד ומסנני מחסנית של 5 מיקרון. "
               "המינון התקין של כלוריד ברזל הוא 0.5 עד 3 mg/L כ-Fe, לפי בדיקת Jar."),
         ("table", ["פרמטר", "יעד", "פעולה"], [
             ["עכירות ביניקה", "מתחת ל-2 NTU", "מעל 2 NTU: בדיקת SDI והגדלת מינון מקריש"],
             ["עכירות אחרי מסנני המדיה", "מתחת ל-0.2 NTU", "מעל 0.2 NTU: שטיפה לאחור של המסנן"],
             ["SDI15 לפני מסנני המחסנית", "מתחת ל-3", "מעל 4: הורדת ספיקת ההזנה והודעה למהנדס"],
             ["הפרש לחצים על מסנן מדיה", "עד 0.6 bar", "0.6 bar או 48 שעות: שטיפה לאחור"],
             ["הפרש לחצים על מסנני מחסנית", "0.2 עד 0.3 bar נקי", "1.0 bar: החלפת מחסניות"],
             ["ORP לפני הממברנות", "מתחת ל-350 mV", "מעל 350 mV: בדיקת מינון SBS"],
         ])],
        [("h", "5. שטיפה לאחור של מסנני המדיה"),
         ("ol", ["מוציאים את המסנן משירות ומנקזים עד 20 cm מעל המדיה.",
                 "שטיפת אוויר במשך 3 דקות.",
                 "שטיפה משולבת אוויר ומים במשך 5 דקות.",
                 "שטיפת מים בלבד במשך 8 דקות, עד שהעכירות במי השטיפה יורדת מתחת ל-5 NTU.",
                 "החזרה לשירות דרך שטיפה ראשונה לניקוז (Filter to waste) במשך 10 דקות."]),
         ("p", "לא שוטפים יותר משני מסננים במקביל, כדי שספיקת ההזנה לקווים לא תרד מתחת לנדרש."),
         ("h", "6. החלפת מסנני מחסנית"),
         ("p", "מחליפים את כל המחסניות בבית המסנן כאשר הפרש הלחצים מגיע ל-1.0 bar, או כל 3 חודשים, המוקדם מביניהם. "
               "החלפה תכופה מפעם בחודש מעידה על בעיה בטיפול המקדים, ויש לבדוק את מסנני המדיה ואת מינון המקריש.")],
    ],
}

CT_SVC = {
    "id": "CT-SVC-2026", "title": "סיכום חוזה שירות: משאבות לחץ גבוה ו-ERD",
    "doc_type": "contract", "tags": ["P-101", "P-102", "ERD-A", "ERD-B"], "level": "confidential",
    "revision": "1", "date": "2026-01-05", "language": "he",
    "pages": [
        [("h", "1. הצדדים ותקופה"),
         ("p", "סיכום פנימי של חוזה השירות בין המתקן לבין \"הידרו-דמה שירותים בע\"מ\", ספק בדיוני שהומצא להדגמה. "
               "הסיכום מסווג חסוי: הוא כולל מחירים ותנאים מסחריים, ומיועד למהנדסים ולמנהל הרכש בלבד."),
         ("table", ["סעיף", "תנאי"], [
             ["תקופת החוזה", "1.1.2026 עד 31.12.2028"],
             ["ציוד מכוסה", "P-101, P-102, ERD קו A, ERD קו B, משאבות בוסטר P-111 ו-P-112"],
             ["דמי שירות שנתיים", "1,240,000 ש\"ח, לפני מע\"מ"],
             ["תנאי תשלום", "שוטף + 45, רבעוני"],
             ["הצמדה", "למדד המחירים לצרכן, פעם בשנה"],
         ])],
        [("h", "2. זמני תגובה וזמינות"),
         ("table", ["חומרת תקלה", "זמן תגובה באתר", "זמן תיקון יעד"], [
             ["קריטית: קו מושבת", "4 שעות", "24 שעות"],
             ["גבוהה: קו בתפוקה מופחתת", "24 שעות", "72 שעות"],
             ["רגילה", "72 שעות", "10 ימי עבודה"],
         ]),
         ("p", "התחייבות זמינות: 97.5% לכל משאבת לחץ גבוה, לכל רבעון. על כל 0.1% מתחת להתחייבות ינוכה 0.5% "
               "מדמי השירות הרבעוניים, עד תקרה של 10% מדמי הרבעון."),
         ("h", "3. תעריפים לעבודה שאינה בחוזה"),
         ("table", ["שירות", "תעריף"], [
             ["טכנאי, שעה", "420 ש\"ח"],
             ["מהנדס, שעה", "650 ש\"ח"],
             ["תוספת מחוץ לשעות העבודה", "50%"],
             ["שיפוץ כללי של משאבת לחץ גבוה", "185,000 ש\"ח למשאבה"],
         ])],
        [("h", "4. חלקי חילוף במלאי קונסיגנציה"),
         ("ul", ["ערכת אטם מכני אחת לכל משאבת לחץ גבוה.",
                 "סט מיסבים אחד לכל משאבת לחץ גבוה.",
                 "רוטור וקרמיקה ליחידת ERD אחת לכל קו.",
                 "החלקים בבעלות הספק עד השימוש, והמתקן משלם רק על מה שהותקן."]),
         ("h", "5. גישה מרחוק"),
         ("p", "גישה מרחוק של הספק למערכות הבקרה מותרת רק דרך שרת הקפיצה (Jump host) של המתקן, לכל חיבור בנפרד, "
               "אחרי אישור של מהנדס התפעול. כל חיבור מוקלט. לספק אסור לשנות נקודות עבודה מרחוק."),
         ("h", "6. אחריות וסיום"),
         ("p", "תקרת האחריות של הספק: 100% מדמי השירות השנתיים. כל צד רשאי לסיים את החוזה בהודעה של 90 יום מראש. "
               "בסיום, הספק מחזיר את כל התיעוד והקלטות הגישה מרחוק תוך 30 יום.")],
    ],
}

DOCS = [DS_HPP, SPEC_MEM, MP_HPP, OP_ERD, CT_SVC]

# ---------------------------------------------------------------- rendering
LTR = re.compile(r"\([A-Za-z0-9°][A-Za-z0-9 .,/%°±+\-:=×~<>³²]*\)"
                 r"|[A-Za-z0-9°][A-Za-z0-9 .,/%°±+\-:=×~<>³²]*[A-Za-z0-9%°³²]|[A-Za-z0-9]")
LEVEL_HE = {"public": "ציבורי", "internal": "פנימי", "confidential": "חסוי"}


def iso(text: str) -> str:
    """Escape, then wrap every Latin/number run in an LTR isolate."""
    return LTR.sub(lambda m: f'<span class="l">{m.group(0)}</span>', html.escape(text, quote=False))


def block(b) -> str:
    kind = b[0]
    if kind == "h":
        return f"<h2>{iso(b[1])}</h2>"
    if kind == "p":
        return f"<p>{iso(b[1])}</p>"
    if kind == "en":
        return f'<p class="en" dir="ltr">{html.escape(b[1])}</p>'
    if kind in ("ul", "ol"):
        return f"<{kind}>" + "".join(f"<li>{iso(x)}</li>" for x in b[1]) + f"</{kind}>"
    if kind == "warn":
        return f'<div class="warn"><b>אזהרה:</b> {iso(b[1])}</div>'
    if kind == "table":
        latin = all(re.fullmatch(r"[\x00-\x7f°³²]*", h) for h in b[1])
        d = ' dir="ltr" class="en"' if latin else ""
        cell = (lambda x: html.escape(x)) if latin else iso
        head = "".join(f"<th>{cell(h)}</th>" for h in b[1])
        rows = "".join("<tr>" + "".join(f"<td>{cell(c)}</td>" for c in r) + "</tr>" for r in b[2])
        return f"<table{d}><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>"
    raise ValueError(kind)


CSS = """
@page { size: A4; }
body { font-family: Arial, sans-serif; font-size: 11pt; color: #13232b; line-height: 1.5; }
.l { unicode-bidi: isolate; direction: ltr; }
.page { break-after: page; }
.page:last-child { break-after: auto; }
.top { display: flex; justify-content: space-between; align-items: flex-start; border-bottom: 2px solid #0e6e78;
       padding-bottom: 6px; margin-bottom: 14px; }
.top h1 { font-size: 17pt; margin: 0; color: #0e6e78; }
.stamp { border: 2px solid #b4442c; color: #b4442c; padding: 3px 8px; font-weight: bold; font-size: 9pt; }
.meta td { border: 1px solid #c9d3d6; padding: 3px 8px; font-size: 9.5pt; }
h2 { font-size: 13pt; color: #0e6e78; margin: 16px 0 6px; }
table { border-collapse: collapse; width: 100%; margin: 8px 0 12px; font-size: 10pt; }
th, td { border: 1px solid #c9d3d6; padding: 4px 8px; text-align: start; vertical-align: top; }
th { background: #e8f1f2; }
.en { font-family: Arial, sans-serif; }
.warn { border-inline-start: 4px solid #b4442c; background: #fbf0ed; padding: 6px 10px; margin: 10px 0; }
.run { color: #5a6b72; font-size: 9pt; margin-bottom: 8px; }
"""


def page_html(doc: dict) -> str:
    meta = [("מספר מסמך", doc["id"]), ("גרסה", doc["revision"]), ("תאריך", doc["date"]),
            ("סיווג", LEVEL_HE[doc["level"]]), ("ציוד", ", ".join(doc["tags"])), ("שפה", doc["language"])]
    first = (f'<div class="top"><h1>{iso(doc["title"])}</h1><span class="stamp">סינתטי · {LEVEL_HE[doc["level"]]}</span></div>'
             '<table class="meta"><tbody>' + "".join(f"<tr><td>{k}</td><td>{iso(v)}</td></tr>" for k, v in meta)
             + "</tbody></table>")
    pages = []
    for i, blocks in enumerate(doc["pages"]):
        head = first if i == 0 else f'<div class="run">{iso(doc["id"])} · {iso(doc["title"])}</div>'
        pages.append(f'<section class="page">{head}{"".join(block(b) for b in blocks)}</section>')
    return (f'<!doctype html><html dir="rtl" lang="he"><head><meta charset="utf-8"><style>{CSS}</style></head>'
            f'<body>{"".join(pages)}</body></html>')


def footer(doc: dict) -> str:
    return ('<div dir="rtl" style="font-family:Arial;font-size:8px;color:#5a6b72;width:100%;padding:0 16mm;'
            'display:flex;justify-content:space-between">'
            f'<span>{NOTICE}</span><span>{doc["id"]} · עמוד <span class="pageNumber"></span> מתוך '
            '<span class="totalPages"></span></span></div>')


def main() -> None:
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    catalog = []
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        for doc in DOCS:
            src = OUT / f"_{doc['id']}.html"
            src.write_text(page_html(doc), encoding="utf-8")
            pg.goto(src.as_uri())
            pg.wait_for_timeout(300)
            pg.pdf(path=str(OUT / f"{doc['id']}.pdf"), format="A4", print_background=True,
                   display_header_footer=True, header_template="<span></span>", footer_template=footer(doc),
                   margin={"top": "16mm", "bottom": "18mm", "left": "16mm", "right": "16mm"})
            src.unlink()
            catalog.append({k: doc[k] for k in ("id", "title", "doc_type", "tags", "level", "revision", "date", "language")}
                           | {"file": f"{doc['id']}.pdf", "synthetic": True})
            print(f"{doc['id']}: {len(doc['pages'])} pages")
        b.close()
    (OUT / "catalog.json").write_text(json.dumps({"_note": NOTICE, "documents": catalog}, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print(f"catalog: {OUT / 'catalog.json'}")


if __name__ == "__main__":
    main()
