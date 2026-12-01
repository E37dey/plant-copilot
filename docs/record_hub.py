"""Record a 90-second silent walkthrough of the Hub with Hebrew captions.

  python docs/record_hub.py            ->  docs/video/hub_90s.mp4

The dashboard must be running on :8600 (PLANT_DEMO_CONTROLS=1). Uses the global python with
Playwright, and ffmpeg on PATH to turn the browser's webm into mp4. Silent on purpose: a voice
track is added separately, and only with the owner's OK.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "video"
TMP = OUT / "_raw"

CAPTION_JS = """(t) => {
  let c = document.getElementById('recCap');
  if (!c) { c = document.createElement('div'); c.id = 'recCap';
    c.style.cssText = 'position:fixed;left:50%;bottom:28px;transform:translateX(-50%);z-index:999;max-width:1100px;'
      + 'background:rgba(4,12,20,.88);color:#F8FAFC;border:1px solid #06B6D4;border-radius:14px;padding:14px 26px;'
      + 'font:600 26px Heebo,sans-serif;direction:rtl;text-align:center;box-shadow:0 10px 40px rgba(0,0,0,.5);transition:opacity .3s';
    document.body.appendChild(c); }
  c.style.opacity = t ? 1 : 0; c.textContent = t || '';
}"""


def main() -> None:
    if TMP.exists():
        shutil.rmtree(TMP)
    TMP.mkdir(parents=True)
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11"])
        ctx = b.new_context(viewport={"width": 1920, "height": 1080}, locale="he-IL",
                            record_video_dir=str(TMP), record_video_size={"width": 1920, "height": 1080})
        pg = ctx.new_page()
        pg.goto("http://127.0.0.1:8600/")
        pg.wait_for_selector("#gate:not([hidden])", timeout=60000)
        pg.select_option("#gateUser", "yossi"); pg.fill("#gatePin", "3333"); pg.click("#gateForm button[type=submit]")
        pg.wait_for_selector("#execKpis .kpi", timeout=60000)
        for v in ("twin", "maint", "approvals", "agents", "eng", "proc", "gov", "roi", "roadmap", "exec"):  # warm every screen
            pg.evaluate(f"location.hash='#/{v}'"); pg.wait_for_timeout(1500)
        t0 = pg.evaluate("performance.now()")

        def cap(text: str, ms: int) -> None:
            pg.evaluate(CAPTION_JS, text); pg.wait_for_timeout(ms)

        def go(view: str, wait: int = 1000) -> None:
            pg.evaluate(CAPTION_JS, ""); pg.evaluate(f"location.hash='#/{view}'"); pg.wait_for_timeout(wait)

        # 1. executive
        cap("מרכז הבקרה: ערך, החלטות פתוחות, עלות ה-AI ואיכות. כל מספר מחושב", 5000)
        # 2. twin
        go("twin"); cap("תאום דיגיטלי: ערכים חיים מהמתקן המדומה. לחיצה על ציוד פותחת אותו", 2500)
        hs = pg.locator("#hotspots .hs").first
        if hs.count():
            hs.click()
        pg.wait_for_timeout(2500)
        # 3. maintenance
        go("maint"); cap("משאבה P-101: אנרגיה, רעידות ומיסבים מול קו בסיס. הזיהוי בקוד", 3800)
        if pg.locator("#pumpWo").is_enabled():
            pg.click("#pumpWo")
        cap("הטיוטה עוברת למרכז האישורים, בלי כפילות. שום דבר לא נשלח לציוד", 2500)
        # 4. approvals
        go("approvals"); cap("אדם מחליט: ראיות, בדיקות של סוכן מבקר, ורק מהנדס שלא הציע מאשר", 4000)
        btn = pg.locator(".ap [data-v=approve]").first
        if btn.count():
            btn.click(); pg.wait_for_timeout(1000)
        cap("ההחלטה נרשמת ביומן ביקורת חתום", 2000)
        # 5. agents
        go("agents"); cap("שמונה רכיבי AI: הרשאות, ריצות, עלות ו-eval לכל אחד", 3500)
        pg.evaluate("document.getElementById('agTimeline').scrollIntoView({block:'center',behavior:'smooth'})")
        cap("ציר ביצוע של ריצה אמיתית: טריגר, הרשאות, כלים, מודל, בדיקת פלט, אישור אדם", 4500)
        # 6. engineering copilot
        go("eng", 1500); pg.fill("#dq", "מהן דרישות הבדיקה של משאבה P-101?"); pg.click("#docBtn")
        cap("שאלה על המסמכים: תשובה רק מתוכם, עם מסמך ועמוד", 2000)
        try:
            pg.wait_for_selector("#docAnswer .txt, #docAnswer .nf", timeout=60000)
        except Exception:
            pass
        cap("לחיצה על המקור פותחת את העמוד עצמו", 3500)
        # 7. procurement
        go("proc"); cap("ספקים: ההצעה הזולה נחסמת, כי היא לא עומדת בדרישה קריטית במפרט", 5000)
        # 8. governance
        go("gov"); cap("ממשל AI: זרימת אישור, הרשאות לכל תפקיד ולכל סוכן, עלות לפי מודל", 3800)
        pg.evaluate("document.querySelector('.gov-d').scrollIntoView({block:'start',behavior:'smooth'})")
        cap("המערכות קוראות בלבד. אין נתיב לשליחת פקודה לבקרה", 4000)
        # 9. ROI
        go("roi"); cap("ערך עסקי: שלושה תרחישים. שעות שמתפנות הן קיבולת, לא כסף בקופה", 2000)
        sl = pg.locator("[data-rs=adoption_pct]")
        for v in ("70", "80", "90"):
            sl.fill(v); pg.wait_for_timeout(700)
        pg.wait_for_timeout(1000)
        # 10. roadmap
        go("roadmap"); cap("90 יום: להבין, להוכיח בשני פיילוטים, ולהרחיב רק מה שעבר את השער", 5000)
        cap("AI Intelligence Hub · אבטיפוס עצמאי לראיון · נתוני הדגמה סינתטיים", 3000)
        t1 = pg.evaluate("performance.now()")
        print(f"walkthrough {round((t1 - t0) / 1000, 1)} s")
        vid = pg.video.path()
        ctx.close(); b.close()
    raw = Path(vid)
    out = OUT / "hub_90s.mp4"
    lead = max(0.0, t0 / 1000 - 0.3)  # cut the sign-in and warm-up
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{lead:.2f}", "-i", str(raw),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "medium", "-an", str(out)], check=True)
    print("saved", out)


if __name__ == "__main__":
    sys.exit(main())
