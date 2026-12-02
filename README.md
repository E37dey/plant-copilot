# Plant Copilot

**AI operations copilot for a simulated seawater desalination plant.** Real sea data (Open-Meteo), a simulated SWRO plant, a read-only MCP server with 15 tools (14 read, 1 proposes), OPC UA live tags and HistoryRead, a CIP (cleaning) forecast, anomaly detection, procurement and contract checks, decision cards with options and their numbers, three agents that act on plant time, and a Hebrew dashboard. Every number comes from deterministic code; the model only picks tools and explains. The AI proposes work orders; a signed-in engineer who did not propose them approves them.

**AI Intelligence Hub (December 2026).** The dashboard is now a 26-screen RTL hub for an AI lead at a water-infrastructure company, on the same server and the same audited tools:

| Screen | What it shows |
|---|---|
| Executive | portfolio value with its basis, pending decisions, AI cost today, measured quality goals |
| Digital twin · Predictive maintenance | live tags on a plant image (3D in a tab), pump P-101 energy/vibration/bearing against baseline, draft inspection |
| Operations & energy | decision cards with options and their numbers, what-if, an energy calculator (`/api/energy`) |
| AI agents | 8 AI components (3 background agents): tools, permission, human gate, runs, cost, eval; a 7-step execution timeline from a real run |
| Engineering copilot · Knowledge base | answers only from 5 documents, with document and page, page viewer, "not found" when the source is thin |
| Procurement | weighted score, 5-year TCO, a critical-gap gate that blocks the cheapest offer, approval request |
| Legal | three synthetic contracts (service, chemical supply, SaaS) against one written playbook of 14 rules: deviations, clauses for counsel, compliant clauses and topics the contract is missing, with a table of which deviation repeats across contracts; clause 12.2, which speaks to an AI system, is flagged and has no effect |
| Approvals | every proposal with evidence and the critic's checks; approve, reject, return; rejection rate |
| Decision center | every decision waiting for a person in one inbox, walked through six steps: question, options, numbers, risks, recommendation, your decision (recorded in the signed log) |
| Automations & flows | the as-is process map with work and wait minutes, a bottleneck detector ranked by share of cycle time, and a "propose automation" button that sends the fix to the approvals center; the to-be flow by AI level |
| Data security | the company's data repositories with owner, classification, connection, readers and personal data, marked live / simulated / planned; security controls computed from the running system |
| Your data | upload a historian CSV export (comma, semicolon or tab, cp1255 or UTF-8, wide or long layout), confirm the column and unit mapping, and the same analytics that run on the simulated plant run on the file, with no language model; every analysis that cannot run names the missing column and why |
| Sites: desalination and wastewater | three sites in one view: the simulated desalination plant, a teaching model of a wastewater plant (aeration, ammonia, recurring rain events) and a site that is not connected, with what it takes to connect it; night over-aeration is found by code, the saving and the ammonia risk come from re-running the model with the proposed setpoint, and the proposal goes to the approvals center |
| Chemicals, lab and membranes | synthetic lab samples against the plant's sensors (the lab decides which of two disagreeing sensors drifted), chemical use and cost per m³, a dosing proposal from a written rule, and membranes from cleaning to replacement, with "not enough history" when that is the case |
| Finance: budget against actual | energy cost computed from the historian, every running hour at the official tariff of that hour; variance split into volume, efficiency and price; the pump finding linked to the efficiency effect; year-end forecast; a monthly report draft that needs approval. Budget and the other ledger lines are synthetic and labelled |
| Drawing to BOM to quote | a DXF drawing (P&ID or skid) read by code (ezdxf, no language model): bill of materials from blocks, attributes and pipe layers, checks (duplicate tag, missing attribute, no catalogue price, change against the previous revision), example tender compliance, and a draft quote that an engineer other than the sender approves. Hostile and oversized files are refused in well under a second. Under the drawing, an AI reading of the sheet image (PNG, JPEG or a PDF page) is measured against the DXF: tags found, missed and invented. It is a list a person checks and never enters the BOM or the price; one real run is recorded with its model, time and cost |
| Forecast and optimisation | for each day, the cheapest plan for the same water against the official tariff of each hour within flow, tank and start-stop limits, against what actually ran, with sensitivity to maximum flow and tank size; an annual estimate as a range by day pattern, only from days in the history; a pump vibration and bearing-temperature trend against datasheet limits with a 95% band and a backtest, and "the trend stopped" instead of a date when it does; a proposal is an operating pattern an engineer approves, nothing is written to the controller |
| AI tool selection and pilots | four solution types (no product names) scored on six criteria for three use cases: a mandatory requirement disqualifies an option even with the top score, weights only rank; what the hub measured about itself is shown apart from the example scores; pilots with a success criterion written in advance, the measurement, and a rule that says continue, change or stop, sent to the approvals center; questions for a vendor before a pilot |
| Adoption and measured value | adoption counted from the logs the system already writes (sign-ins, questions, proposals, decisions, unused features) with the next training step from written rules; names are shown to engineers only; a value ledger that separates what the portfolio estimates from what was measured; membrane cleanings before and after from the historian, with what else moved in the same windows |
| AI governance | human-approval flow, permissions by role and by agent, cost by model, data classification, filterable signed audit log |
| ROI · Innovation · 90-day plan | three scenarios; kanban, impact matrix and idea submission scored by one written formula; weekly gantt and decision gates |
| Settings | model routing rules, daily budget, users and roles, demo reset |

Real public data, each figure with its source (`docs/REAL_DATA.md`): the official time-of-use electricity tariff (Electricity Authority, table 5.2-1) feeds the energy calculator as a flat-load average and the finance screen hour by hour, and national desalination facts (State Comptroller, Water Authority) give the context for intake early warning. Pilot deployment layer, off by default (`docs/DEPLOYMENT.md`): SSO through a reverse proxy, `/healthz` and `/readyz`, security headers, audit copy to a SIEM over syslog, retention, Docker and Caddy. Security review with fixes and regression tests (`docs/SECURITY_REVIEW.md`). The seven newest screens are plug-ins: each lives in its own files and registers itself (`docs/PLUGIN_SCREENS.md`), and each was reviewed by an independent pass before it was accepted. Tests: 470 backend (`pytest -q`) and 72 browser tests (`pytest -m ui tests/ui`).

Walkthrough films, silent with Hebrew captions: [`docs/video/hub_90s_silent.mp4`](docs/video/hub_90s_silent.mp4) (90 s) and [`docs/video/hub_walkthrough_silent.mp4`](docs/video/hub_walkthrough_silent.mp4) (4:21), built from stills with HyperFrames (`docs/video/capture_hub.py`, `docs/video/hf/build.py`).

Run it: `start_demo.cmd` on Windows, or open the repository in GitHub Codespaces (Code -> Codespaces): the server starts by itself on port 8600 (`.devcontainer/`).

Interview mode (90 s / 3 min / 5 min / focus on 3 use cases) and offline mode with prerecorded answers. Demo script: [`docs/DEMO_SCRIPT_HE.md`](docs/DEMO_SCRIPT_HE.md). Why FastAPI and plain JS rather than Next.js: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

What was done against the usual weaknesses of a demo, with open-source tools where they exist:

- **Static dashboard, no decision support**: the first screen is the open decisions (pump: now / inside the next clean / wait; CIP: early / on the forecast / a week later), each option with lost m3, shekels, energy until then and the weekly average against the commitment, a recommendation, and a what-if slider for the CIP date. Three agents run on plant time, read through the same audited tools, and cannot change the plant: a shift briefer (Haiku writes 4 lines from facts; any number not in the facts falls back to a template), a work-order drafter (a high anomaly that lasted a day and has no open order), and a critic that checks every new order before an engineer sees it. Onboarding: a guided tour and a "how it works" page with five diagrams.

- **Circularity** (the same person plants the faults and writes the rules): `python -m plant_copilot blind` injects fault types the rules were never built for, with labels hidden from the detector. A generic detector (PyOD ECOD + per-feature check + flatline check), thresholded on fault-free runs only, found 20/20 on the holdout at 0.54 false alarms per 30 days; the existing rules flagged the right train in 20%.
- **Forecast quality**: normalization follows vendor formulas (FilmTec TCF and polarization, Hydranautics log-mean); the analytics imports nothing from the simulator. `python -m plant_copilot backtest` checks it on 51 cleans and about 3,000 forecasts, each made only from data up to its hour. Useful about two weeks ahead on a fast-fouling train, not months ahead.
- **Eval**: 25 scenarios, including 5 attacks modelled on AgentDojo, garak and PyRIT. Every answer is graded by deterministic checks and by a separate LLM judge (Claude Sonnet via DeepEval GEval) against the expected behaviour and the tool results, run 3 times; a sample goes to `evals/human_review.csv` for a person. A regression gate, not proof.
- **Cost**: rule-based routing, Haiku by default and Opus for actions, contracts, several questions or a suspected injection; quality and cost per model are reported by the eval.
- **Security and AI governance**: the API answers nothing before sign-in (viewer, operator, engineer); each agent has its own closed list of tools (only the drafter can propose, nothing can approve); PBKDF2 PINs, HMAC-signed tokens with revocation, login lockout; an HMAC-signed hash-chained audit log with a cross-process file lock; a second-opinion injection screen on documents (Haiku); moving the plant clock is a demo tool, off unless `PLANT_DEMO_CONTROLS=1`. `/static/governance.html`: data-flow diagram by IEC 62443 zones (what leaves the plant: the question and tool results only), a card per AI component, the rules enforced in code, and a mapping to NIST AI RMF, ISO/IEC 42001 and IEC 62443 with the gaps. Demo-grade still: PIN instead of SSO, local audit file.
- **Integration**: history over OPC UA HistoryRead, cross-checked hour by hour against the local copy; adapters for SAP PM (`API_MAINTENANCEORDER`) and AVEVA PI Web API, written to the published APIs and **not tested against real systems**.

Demo users (data/users.json): noa 4444 (viewer), dana 1111 (operator), eiliya 2222 and yossi 3333 (engineers).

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
| שרת MCP (`mcp_server.py`) | 15 כלים ל-Claude Desktop או Claude Code. 14 קוראים בלבד, ואחד רק מציע הזמנת עבודה. |
| החלטות (`decisions.py`) | ההחלטות הפתוחות של היום, כל אחת עם אפשרויות ומספרים: ייצור שאבד, שקלים, אנרגיה עודפת עד אז וממוצע שבועי מול ההתחייבות. המלצה, ביטחון, וסליידר "ומה אם" לתאריך הניקוי. הכול מחושב בקוד. |
| סוכנים (`agents.py`) | שלושה סוכנים לפי שעון המתקן: תדריך משמרת (Haiku כותב 4 שורות מעובדות בלבד, מספר שלא בעובדות מחזיר לתבנית), מכין טיוטת הזמנת עבודה לחריגה חמורה שנמשכת יום, וסוכן מבקר שבודק כל הזמנה חדשה (כפילות, מספרים מול הכלים, התנגשות עם ניקוי). קוראים דרך אותם כלים, נרשמים ביומן, ולא יכולים לשנות את המתקן או לאשר. |
| דשבורד (`web/`) | החלטות ופיד סוכנים בראש המסך, סיור מודרך ודף "איך זה עובד" עם חמישה תרשימים. תצוגת תהליך בתלת-ממד (three.js), גרפים, חריגות, "שאל את המתקן" עם מחיר לכל שאלה, אישור הזמנות עבודה ויומן ביקורת. |
| מערכת אחזקה (`workorders.py`, `cmms.py`) | אחרי אישור של אדם ההזמנה נשלחת ל-Airtable. מתאם ל-SAP PM (API_MAINTENANCEORDER) מוכן, לא נבדק מול SAP אמיתי. |
| OPC UA והיסטוריה (`opcua_link.py`, `historian_sources.py`) | תגיות חיות ו-HistoryRead כמו Historian אמיתי, לקריאה בלבד. נבדק מול העותק המקומי שעה מול שעה. מתאם ל-PI Web API מוכן, לא נבדק מול PI אמיתי. |
| רכש ומשפטי (`procurement.py`) | השוואת הצעות ספקים מול מפרט ותקציב, ובדיקת חוזה מול מדיניות עם מספרי סעיפים. המלצה בלבד. |
| בקרות (`guard.py`, `auth.py`, `router.py`) | קודים מוצפנים (PBKDF2), טוקן חתום, נעילה אחרי 5 ניסיונות, הפרדת תפקידים, השבתת AI בלחיצה, סינון עקיפה בשאלה ובמסמכים (דפוסים, ובדיקה שנייה במודל קטן), ניתוב בין מודל קטן לגדול ותקרת עלות יומית. |
| בדיקת אמון (`evals.py`) | 25 תרחישים, כולל 5 תקיפות לפי AgentDojo, garak ו-PyRIT. כל תשובה נבדקת בבדיקות קבועות ובשופט נפרד (Claude Sonnet דרך DeepEval), 3 ריצות, ומדגם לבדיקה אנושית. מבחן רגרסיה, לא הוכחה. |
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

470 בדיקות שרת ו-72 בדיקות דפדפן. ביניהן: לולאת העוזר מול לקוח מדומה, בדיקת ארגומנטים לכל כלי, חודש של ריצה חיה, ההיסטוריה לקריאה בלבד ברמת מסד הנתונים, שלוש התקלות מזוהות, הנוהל מסרב כשאין לו מקור, שמות העובדים מוסתרים, כל קריאה נרשמת ביומן, והזמנת עבודה לא עוברת בלי אישור של אדם.

## מגבלות

- המתקן מדומה, ולכן גם מודל החיזוי נבדק רק מול הסימולציה. במתקן אמיתי צריך לכייל את הספים ואת שיטת החיזוי מול ההיסטוריה של המתקן עצמו.
- החיזוי הוא התאמה לינארית על 14 הימים האחרונים. זו נקודת התחלה מוסברת, לא מודל למידת מכונה.
- נתוני Open-Meteo הם נתוני מודל ולא מדידה של מצוף.

ארכיטקטורה ופריסה במתקן אמיתי: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). תסריט הדגמה של 3 דקות: [docs/DEMO.md](docs/DEMO.md).

נבנה על ידי איליה נודלמן, עם Claude Code.

</div>
