# Plant Copilot

**AI operations copilot for a simulated seawater desalination plant.** Real sea data (Open-Meteo), a simulated SWRO plant, a read-only MCP server with 14 tools (13 read, 1 proposes), OPC UA live tags and HistoryRead, a CIP (cleaning) forecast, anomaly detection, procurement and contract checks, and a Hebrew dashboard. Every number comes from deterministic code; the model only picks tools and explains. The AI proposes work orders; a signed-in engineer who did not propose them approves them.

What was done against the usual weaknesses of a demo, with open-source tools where they exist:

- **Circularity** (the same person plants the faults and writes the rules): `python -m plant_copilot blind` injects fault types the rules were never built for, with labels hidden from the detector. A generic detector (PyOD ECOD + per-feature check + flatline check), thresholded on fault-free runs only, found 20/20 on the holdout at 0.54 false alarms per 30 days; the existing rules flagged the right train in 20%.
- **Forecast quality**: normalization follows vendor formulas (FilmTec TCF and polarization, Hydranautics log-mean); the analytics imports nothing from the simulator. `python -m plant_copilot backtest` checks it on 51 cleans and about 3,000 forecasts, each made only from data up to its hour. Useful about two weeks ahead on a fast-fouling train, not months ahead.
- **Eval**: 22 scenarios, including 5 attacks modelled on AgentDojo, garak and PyRIT. Every answer is graded by deterministic checks and by a separate LLM judge (Claude Sonnet via DeepEval GEval) against the expected behaviour and the tool results, run 3 times; a sample goes to `evals/human_review.csv` for a person. A regression gate, not proof.
- **Cost**: rule-based routing, Haiku by default and Opus for actions, contracts, several questions or a suspected injection; quality and cost per model are reported by the eval.
- **Security**: PBKDF2 PINs, HMAC-signed tokens with revocation, login lockout, HMAC-signed hash-chained audit log, and a second-opinion injection screen on documents (Haiku). Demo-grade still: PIN instead of SSO, local audit file.
- **Integration**: history over OPC UA HistoryRead, cross-checked hour by hour against the local copy; adapters for SAP PM (`API_MAINTENANCEORDER`) and AVEVA PI Web API, written to the published APIs and **not tested against real systems**.

Demo users (data/users.json): dana 1111 (operator), eiliya 2222 and yossi 3333 (engineers).

- Run: `pip install -e ".[dev]"` then `python -m plant_copilot web` → http://127.0.0.1:8600 (start it 5 to 10 minutes before a demo)
- MCP: `python -m plant_copilot init` then point Claude Desktop/Code at `python -m plant_copilot mcp`
- Tests: `python -m pytest -q` · Eval: `python -m plant_copilot eval --repeat 3` (needs `ANTHROPIC_API_KEY`)
- Blind test: `python -m plant_copilot blind` · Forecast backtest: `python -m plant_copilot backtest`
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
| ניתוח (`analytics.py`, `blind_test.py`) | מדדים, נרמול לפי נוסחאות היצרן (FilmTec ו-Hydranautics), חיזוי ניקוי עם חלון וביטחון, וזיהוי חריגות בכללים ובגלאי כללי בקוד פתוח (PyOD). המודל לא מחשב אף מספר, והניתוח לא מייבא כלום מהסימולטור. |
| נוהל הפעלה (`procedures.py`) | חיפוש בנוהל ההפעלה, עם מספר סעיף לכל תשובה (למשל OM-3.1). כשהנוהל לא מכסה את השאלה, המערכת אומרת שאין לה מקור, ולא מנחשת. |
| ממשל (`governance.py`) | סיווג מידע (שמות עובדים מוסתרים), ויומן ביקורת לכל קריאה עם שרשרת hash וחתימה במפתח, כך שעריכה מתגלה גם אם מחשבים מחדש את כל ה-hash. |
| שרת MCP (`mcp_server.py`) | 14 כלים ל-Claude Desktop או Claude Code. 13 קוראים בלבד, ואחד רק מציע הזמנת עבודה. |
| דשבורד (`web/`) | תצוגת תהליך בתלת-ממד (three.js), גרפים, חריגות, "שאל את המתקן" עם מחיר לכל שאלה, אישור הזמנות עבודה ויומן ביקורת. |
| מערכת אחזקה (`workorders.py`, `cmms.py`) | אחרי אישור של אדם ההזמנה נשלחת ל-Airtable. מתאם ל-SAP PM (API_MAINTENANCEORDER) מוכן, לא נבדק מול SAP אמיתי. |
| OPC UA והיסטוריה (`opcua_link.py`, `historian_sources.py`) | תגיות חיות ו-HistoryRead כמו Historian אמיתי, לקריאה בלבד. נבדק מול העותק המקומי שעה מול שעה. מתאם ל-PI Web API מוכן, לא נבדק מול PI אמיתי. |
| רכש ומשפטי (`procurement.py`) | השוואת הצעות ספקים מול מפרט ותקציב, ובדיקת חוזה מול מדיניות עם מספרי סעיפים. המלצה בלבד. |
| בקרות (`guard.py`, `auth.py`, `router.py`) | קודים מוצפנים (PBKDF2), טוקן חתום, נעילה אחרי 5 ניסיונות, הפרדת תפקידים, Kill switch, סינון עקיפה בשאלה ובמסמכים (דפוסים, ובדיקה שנייה במודל קטן), ניתוב בין מודל קטן לגדול ותקרת עלות יומית. |
| בדיקת אמון (`evals.py`) | 22 תרחישים, כולל 5 תקיפות לפי AgentDojo, garak ו-PyRIT. כל תשובה נבדקת בבדיקות קבועות ובשופט נפרד (Claude Sonnet דרך DeepEval), 3 ריצות, ומדגם לבדיקה אנושית. מבחן רגרסיה, לא הוכחה. |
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
