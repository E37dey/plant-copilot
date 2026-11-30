"""Record a captioned 3-minute backup video of the dashboard demo (no voice).

  1. run the dashboard:  python -m plant_copilot web
  2. python docs/record_demo.py          ->  docs/video/plant_copilot_demo.mp4

It follows DEMO.md. One real assistant question is asked (about $0.04). Re-run any time:
the walkthrough is scripted, so the video always shows the current build.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8600"
OUT = Path(__file__).resolve().parent / "video"
W, H = 1440, 900

CAPTION_JS = """
(t) => {
  let el = document.getElementById('__cap');
  if (!el) {
    el = document.createElement('div'); el.id = '__cap';
    Object.assign(el.style, {position:'fixed', left:'50%', bottom:'24px', transform:'translateX(-50%)', zIndex:99999,
      maxWidth:'1100px', padding:'14px 22px', borderRadius:'12px', background:'rgba(8,16,22,.88)', color:'#fff',
      font:'600 22px/1.45 Assistant, Arial, sans-serif', direction:'rtl', textAlign:'center',
      boxShadow:'0 6px 24px rgba(0,0,0,.35)', border:'1px solid rgba(79,193,201,.6)'});
    document.body.appendChild(el);
  }
  el.textContent = t; el.style.display = t ? 'block' : 'none';
}
"""


def main() -> None:
    OUT.mkdir(exist_ok=True)
    tmp = OUT / "_raw"
    shutil.rmtree(tmp, ignore_errors=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(tmp),
                            record_video_size={"width": W, "height": H}, locale="he-IL")
        pg = ctx.new_page()

        def cap(text: str, secs: float = 0) -> None:
            pg.evaluate(CAPTION_JS, text)
            if secs:
                pg.wait_for_timeout(int(secs * 1000))

        def to(sel: str) -> None:
            pg.locator(sel).first.scroll_into_view_if_needed()
            pg.evaluate("s => document.querySelector(s).scrollIntoView({behavior:'smooth', block:'center'})", sel)
            pg.wait_for_timeout(900)

        pg.goto(BASE)
        pg.wait_for_selector("#anomList li", timeout=30000)
        pg.wait_for_timeout(1500)
        cap("מתקן התפלה בדיוני עם שני קווי RO. טמפרטורת הים והגלים אמיתיים, מ-Open-Meteo מול פלמחים.", 7)
        cap("המתקן עצמו מדומה. הנקודה הירוקה: הנתונים זורמים, שעה מדומה כל 3 שניות. הכלים קוראים בלבד.", 7)

        to("#twin")
        box = pg.locator("#twin").bounding_box()
        if box:
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            pg.mouse.move(cx, cy); pg.mouse.down()
            for i in range(30):
                pg.mouse.move(cx + i * 8, cy + (i % 10)); pg.wait_for_timeout(40)
            pg.mouse.up()
        cap("תצוגת תהליך: יניקה, טיפול מקדים, משאבות, שני קווי RO ותוצר. משאבה A מסומנת באדום.", 6)
        to("#anomList")
        cap("שלוש חריגות שזוהו בקוד, לא במודל: נצילות משאבה מול מודל שנלמד, סטיית חיישן, ואירוע עכירות.", 8)

        to("#npfChart")
        cap("ספיקה מנורמלת ל-25 מעלות. בלי נרמול, כל חורף נראה כמו התלכלכות.", 6)
        to("#forecasts")
        cap("חיזוי מתי כל קו יגיע לסף הניקוי של OM-3.1, עם חלון וביטחון. כלי לתכנון, לא תחזית מדויקת.", 8)

        # sign in as the operator and ask the plant
        pg.evaluate("window.scrollTo({top:0, behavior:'smooth'})"); pg.wait_for_timeout(800)
        cap("כניסה כמפעילה. ההרשאות נקבעות בשרת לפי המשתמש, לא לפי מה שהדפדפן אומר.", 2)
        pg.select_option("#loginUser", "dana"); pg.fill("#loginPin", "1111"); pg.wait_for_timeout(600)
        pg.click("#loginForm button[type=submit]"); pg.wait_for_timeout(2500)

        to("#askForm")
        cap("שאל את המתקן: Claude לא רואה את מסד הנתונים. הוא בוחר כלים, הם מחזירים מספרים, והוא מסביר.", 1)
        pg.fill("#q", "למה האנרגיה בקו A עלתה?"); pg.wait_for_timeout(1200)
        pg.click("#askBtn")
        pg.wait_for_selector("#answer .txt, #answer .err-box", timeout=120000)
        pg.wait_for_timeout(1500)
        to("#answer")
        cap("התשובה מצטטת סעיף בנוהל. מתחת: הכלים שנקראו. מימין: כמה עלתה השאלה, מחושב מהטוקנים.", 10)
        to("#costBox")
        cap("שאלה עולה כמה סנטים. החיסכון האמיתי נמדד בפיילוט מול Baseline, לא בהערכה.", 6)

        # propose from an anomaly, then a different engineer approves
        to("#anomList")
        btn = pg.locator("#anomList [data-wo]").first
        cap("מהחריגה: הצעת הזמנת עבודה. ה-AI והמפעיל רק מציעים.", 2)
        if btn.count():
            btn.click(); pg.wait_for_timeout(2000)
        pg.evaluate("window.scrollTo({top:0, behavior:'smooth'})"); pg.wait_for_timeout(800)
        pg.click("#logoutBtn"); pg.wait_for_timeout(1200)
        cap("מהנדס אחר מתחבר ומאשר. מי שהציע לא יכול לאשר את אותה הזמנה.", 2)
        pg.select_option("#loginUser", "eiliya"); pg.fill("#loginPin", "2222")
        pg.click("#loginForm button[type=submit]"); pg.wait_for_timeout(2500)
        to("#woList")
        ok = pg.locator("#woList [data-ok]").first
        if ok.count():
            ok.click(); pg.wait_for_timeout(2500)
        cap("ההזמנה אושרה ונשלחה ל-Airtable, עם שם המאשר מההתחברות. אצלכם זה יכול להיות SAP PM.", 7)
        to("#auditTbl")
        cap("כל קריאה נרשמת ביומן. כל רשומה כוללת hash של הקודמת, כך שעריכה או מחיקה מתגלות.", 7)
        to("#killBtn")
        cap("עצירת חירום: כל מפעיל יכול לעצור את העוזר ואת ההצעות. רק מהנדס מפעיל מחדש.", 6)

        pg.goto(BASE + "/static/implementation.html"); pg.wait_for_timeout(2500)
        cap("תוכנית ההטמעה: As-Is, חיכוכים, User Stories, MVP ו-Trusted AI.", 6)
        pg.evaluate("() => { const g = document.querySelector('.gate'); if (g) g.scrollIntoView({behavior:'smooth', block:'center'}); }")
        pg.wait_for_timeout(1000)
        cap("סט של 17 תרחישים, כולל Prompt Injection בתוך חוזה, רץ 3 פעמים. GO בכל הריצות. מבחן רגרסיה, לא הוכחה.", 9)
        pg.evaluate("window.scrollTo({top: document.body.scrollHeight, behavior:'smooth'})"); pg.wait_for_timeout(1200)
        cap("במתקן אמיתי: עותק לקריאה בלבד של ה-Historian, מקרה שימוש אחד שכואב, ומדידה של לפני ואחרי.", 8)
        cap("", 1)

        video = pg.video.path()
        ctx.close(); b.close()

    mp4 = OUT / "plant_copilot_demo.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "23", "-preset", "medium", "-movflags", "+faststart", str(mp4)], check=True)
    shutil.rmtree(tmp, ignore_errors=True)
    print("saved", mp4)


if __name__ == "__main__":
    sys.exit(main())
