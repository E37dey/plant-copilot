# Plant Copilot

**AI operations copilot for a simulated seawater desalination plant.** Real sea data (Open-Meteo), simulated SWRO plant with three planted faults, a read-only MCP server with 12 tools (11 read, 1 proposes), an OPC UA read-only client, a fouling (CIP) forecast, rule-based anomaly detection, procurement and contract checks, and a Hebrew dashboard with a three.js process view. Every number comes from deterministic code; the model only picks tools and explains. The AI proposes work orders; a signed-in engineer who did not propose them approves them before they reach Airtable. Kill switch, daily cost cap, prompt-injection screen (also on tool results), hash-chained audit log, and a 17-scenario Go/No-Go eval run 3 times with a numeric grounding check.

Demo-grade on purpose: sign-in is a PIN per demo user (data/users.json: dana 1111 operator, eiliya 2222 and yossi 3333 engineers), where a real site would use SSO; the audit log is a local file, tamper-evident but not write-once; the injection screen is a pattern match, so the real control is that the model has no action beyond a proposal.

- Run: `pip install -e ".[dev]"` then `python -m plant_copilot web` → http://127.0.0.1:8600
- MCP: `python -m plant_copilot init` then point Claude Desktop/Code at `python -m plant_copilot mcp`
- Tests: `python -m pytest -q` (24 tests) · Eval: `python -m plant_copilot eval --repeat 3` (needs `ANTHROPIC_API_KEY`, about $1.2)
- Forecast backtest: `python -m plant_copilot backtest` (each real CIP, forecasts made only from data up to that hour)
- Implementation plan (As-Is, friction, User Stories, Trusted AI, rollout gates): `/static/implementation.html`, `docs/`

Only the sea data is real. The plant and its faults are simulated; no company data is used.

---

<div dir="rtl">

# Plant Copilot · עוזר AI לתפעול מתקן התפלה

עוזר תפעול למתקן התפלה בדיוני עם שני קווי אוסמוזה הפוכה. המערכת קוראת את היסטוריית הנתונים של המתקן, חוזה מתי כל קו יצטרך ניקוי ממברנות (CIP), מזהה חריגות, ועונה על שאלות בעברית עם הפניה לנוהל ההפעלה. כל פעולת אחזקה היא הצעה בלבד, ונכנסת לביצוע רק אחרי אישור של אדם.

> **מה אמיתי ומה מדומה:** טמפרטורת מי הים וגובה הגלים מול חוף פלמחים מגיעים מ-[Open-Meteo](https://open-meteo.com/) (נתוני מודל ציבוריים, מתעדכנים כל שעה). המתקן עצמו, כולל שלוש תקלות שתוכננו מראש, הוא סימולציה. לא נעשה שימוש בנתונים של אף חברה.

## מה יש כאן

| שכבה | מה היא עושה |
|---|---|
| סימולטור (`simulator.py`) | מתקן SWRO עם שני קווים, 400 קוב לשעה הזנה לקו, השבה 45%. הממברנות מתלכלכות בהדרגה לפי טמפרטורת הים והגלים, וניקוי CIP של 18 שעות מחזיר את רובה. חלק מההתלכלכות לא חוזר (בלתי הפיך), כמו במתקן אמיתי. כותב היסטוריה שעתית של 90 יום, וממשיך בזמן אמת מואץ. |
| ניתוח (`analytics.py`) | מדדים (אנרגיה סגולית, השבה, דחיית מלחים), נרמול ל-25 מעלות, חיזוי של מועד הניקוי הבא עם חלון וביטחון, וזיהוי חריגות מבוסס כללים. המודל לא מחשב אף מספר. |
| נוהל הפעלה (`procedures.py`) | חיפוש בנוהל ההפעלה, עם מספר סעיף לכל תשובה (למשל OM-3.1). כשהנוהל לא מכסה את השאלה, המערכת אומרת שאין לה מקור, ולא מנחשת. |
| ממשל (`governance.py`) | סיווג מידע (שמות עובדים מוסתרים כברירת מחדל), ויומן ביקורת לכל קריאה לכלי עם שרשרת hash, כך שעריכה או מחיקה של רשומה מתגלות. |
| שרת MCP (`mcp_server.py`) | 12 כלים ל-Claude Desktop או Claude Code. 11 קוראים בלבד, ואחד רק מציע הזמנת עבודה. |
| דשבורד (`web/`) | תצוגת תהליך בתלת-ממד (three.js), גרפים, חריגות, "שאל את המתקן" עם מחיר לכל שאלה, אישור הזמנות עבודה ויומן ביקורת. |
| Airtable (`workorders.py`) | אחרי אישור של אדם, ההזמנה נשלחת לטבלה ב-Airtable. בלי מפתח היא נשמרת מקומית. |
| OPC UA (`opcua_link.py`) | שער מדומה שמפרסם תגיות חיות בפרוטוקול התעשייתי. העוזר מתחבר כלקוח וקורא בלבד, וכל ניסיון כתיבה נדחה (BadUserAccessDenied). |
| רכש ומשפטי (`procurement.py`) | השוואת הצעות ספקים מול מפרט ותקציב, ובדיקת חוזה מול מדיניות עם מספרי סעיפים. המלצה בלבד. |
| בקרות (`guard.py`, `auth.py`) | התחברות לפי משתמש (קוד PIN בהדגמה, SSO במתקן אמיתי), הרשאות לפי תפקיד והפרדת תפקידים: מי שהציע לא מאשר. Kill switch שנשמר בקובץ ועוצר גם את שרת ה-MCP. סינון ניסיונות עקיפה בשאלה ובתוך מסמכים, תקרת עלות יומית ומדדי תפעול (P95, עלות לשאלה, שיעור Override). |
| בדיקת אמון (`evals.py`) | 17 תרחישים, כולל 8 סוגי מקרי קצה, Prompt Injection ישיר ועקיף (בתוך סעיף בחוזה), שלוש ריצות וההחלטה לפי הגרועה, ובדיקה שכל מספר בתשובה מופיע בתוצאת כלי. מבחן רגרסיה, לא הוכחה. |
| תוכנית הטמעה (`implementation.html`) | As-Is עם חיכוכים ו-Exception Tax, To-Be עם רמות אוטומציה, User Stories עם קריטריוני קבלה, סיכונים, פרסונות, התנגדויות ושערי מעבר. |

## שלוש התקלות שתוכננו מראש

1. **משאבת לחץ גבוה בקו A** מאבדת נצילות מיום 70. ההספק עולה מעל מה שמודל המשאבה (נלמד מ-21 הימים הראשונים) צופה לאותו לחץ וספיקה.
2. **חיישן מוליכות שני בקו B** זז מיום 80, כ-3 µS/cm ליום, עד תקרה של 45.
3. **אירוע עכירות ביניקה** ביום 76, שמאיץ התלכלכות בשני הקווים.

הבדיקות מוודאות שכל שלוש התקלות מזוהות, ושאין התרעת שווא על המשאבה התקינה.

## הפעלה

```powershell
cd plant-copilot
python -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"
.\.venv\Scripts\python -m plant_copilot web
```

אחר כך לפתוח את `http://127.0.0.1:8600`. העוזר בדשבורד צריך מפתח API: ממלאים את `ANTHROPIC_API_KEY` בקובץ `keys-setup.txt` (או `.env`). כל השאר עובד גם בלי מפתח. כדי להציע או לאשר הזמנת עבודה מתחברים בראש המסך: דנה (מפעילה, 1111), איליה או יוסי (מהנדסים, 2222 ו-3333). אלה משתמשי הדגמה בלבד.

> **קנה מידה:** 180 קוב לשעה לקו זה מתקן הדגמה קטן. החישוב באגף ה-RO בלבד (בלי יניקה, טיפול מקדים ורה-מינרליזציה), ולכן האנרגיה הסגולית נמוכה מזו של מתקן שלם.

### חיבור ל-Claude Code או ל-Claude Desktop (בלי מפתח API)

```json
{
  "mcpServers": {
    "plant-copilot": {
      "command": "C:/path/to/plant-copilot/.venv/Scripts/python.exe",
      "args": ["-m", "plant_copilot", "mcp"],
      "env": { "PYTHONPATH": "C:/path/to/plant-copilot/src" }
    }
  }
}
```

צריך להריץ קודם `python -m plant_copilot init` כדי ליצור את ההיסטוריה. אחר כך שואלים, למשל: "מתי קו B יצטרך ניקוי?", "יש חריגות?", "מה הנוהל כשהעכירות עולה?".

## בדיקות

```powershell
.\.venv\Scripts\python -m pytest -q
```

15 בדיקות. ביניהן: לולאת העוזר מול לקוח מדומה, בדיקת ארגומנטים לכל כלי, חודש של ריצה חיה, ההיסטוריה לקריאה בלבד ברמת מסד הנתונים, שלוש התקלות מזוהות, הנוהל מסרב כשאין לו מקור, שמות העובדים מוסתרים, כל קריאה נרשמת ביומן, והזמנת עבודה לא עוברת בלי אישור של אדם.

## מגבלות

- המתקן מדומה, ולכן גם מודל החיזוי נבדק רק מול הסימולציה. במתקן אמיתי צריך לכייל את הספים ואת שיטת החיזוי מול ההיסטוריה של המתקן עצמו.
- החיזוי הוא התאמה לינארית על 14 הימים האחרונים. זו נקודת התחלה מוסברת, לא מודל למידת מכונה.
- נתוני Open-Meteo הם נתוני מודל ולא מדידה של מצוף.

ארכיטקטורה ופריסה במתקן אמיתי: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). תסריט הדגמה של 3 דקות: [docs/DEMO.md](docs/DEMO.md).

נבנה על ידי איליה נודלמן, עם Claude Code.

</div>
