"""Record the narrated backup video of the dashboard demo.

  1. run the dashboard 5 to 10 minutes before:  python -m plant_copilot web
  2. python docs/record_demo.py      ->  docs/video/plant_copilot_demo.mp4

Narration: docs/video/narration.json, voiced per screen into docs/video/vo/<id>.mp3
(EILIYA, the author's ElevenLabs voice). Each screen is held at least as long as its
clip, the start time of every screen is logged, and ffmpeg lays each clip at that time.
Without the vo/ folder the video is recorded silent, with captions only.
One real assistant question is asked (a few cents).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8600"
OUT = Path(__file__).resolve().parent / "video"
VO = OUT / "vo"
W, H = 1440, 900
GAP = 0.6  # silence between screens, seconds
# A small colored square in the corner changes color on every screen switch. The recorder's clock
# drifts while the page is busy, so the narration is laid where the square changes in the video.
MARK = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255), (0, 255, 255),
        (255, 128, 0), (128, 0, 255), (0, 128, 64), (200, 50, 100), (128, 128, 0), (60, 200, 120),
        (128, 64, 0), (0, 96, 160), (255, 160, 200)]

_EV = json.loads((Path(__file__).resolve().parent.parent / "evals" / "results.json").read_text(encoding="utf-8"))
_BT = json.loads((Path(__file__).resolve().parent.parent / "evals" / "backtest.json").read_text(encoding="utf-8"))
END_SLIDE = f"""<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Assistant:wght@400;700;800&family=IBM+Plex+Mono:wght@500&display=swap" rel="stylesheet">
<style>body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#0B1820;color:#E6EEF0;
font-family:Assistant,Arial,sans-serif}} .w{{text-align:center;max-width:1100px}} h1{{font-size:64px;margin:0;font-weight:800}}
h1 span{{color:#4FC1C9}} .sub{{font-size:28px;color:#97A9AF;margin:10px 0 44px}} .row{{display:flex;gap:28px;justify-content:center;margin-bottom:44px}}
.t{{border:1px solid #2A3A42;border-radius:14px;padding:18px 26px;min-width:250px}} .t b{{display:block;font-size:40px;color:#4FC1C9}}
.t span{{font-size:20px;color:#97A9AF}} .name{{font-size:34px;font-weight:700}} .url{{font-family:'IBM Plex Mono',monospace;font-size:26px;color:#4FC1C9;direction:ltr;margin-top:8px}}</style></head>
<body><div class="w"><h1>Plant Copilot <span>· עוזר AI לתפעול מתקן התפלה</span></h1>
<div class="sub">הוכחת היתכנות: נתוני ים אמיתיים, מתקן מדומה, אדם מאשר כל פעולה</div>
<div class="row"><div class="t"><b><bdi dir="ltr">{" / ".join(f"{round(x*100)}%" for x in _EV.get("pass_rates", [_EV["pass_rate"]]))}</bdi></b><span>{len(_EV['results'])} תרחישים × 3, שופט נפרד</span></div>
<div class="t"><b>{_EV['grounding']['rate_pct']}%</b><span>מהמספרים מעוגנים בתוצאת כלי</span></div>
<div class="t"><b>{(_BT.get('many_cycles') or _BT)['by_train_horizon']['B']['last_7_days']['mae_days']} ימים</b><span>טעות חיזוי בשבוע שלפני ניקוי</span></div></div>
<div class="name">איליה נודלמן</div><div class="url">github.com/E37dey/plant-copilot</div>
<div style="margin-top:26px;font-size:18px;color:#97A9AF">הקריינות בקול שלי, משוכפל ב-ElevenLabs. גם זה חלק מהעבודה עם AI.</div></div></body></html>"""
MARK_JS = """
(c) => {
  let m = document.getElementById('__mark');
  if (!m) { m = document.createElement('div'); m.id = '__mark';
    Object.assign(m.style, {position:'fixed', left:'4px', bottom:'4px', width:'8px', height:'8px', zIndex:100000});
    document.body.appendChild(m); }
  m.style.background = c;
}
"""

CAPTION_JS = """
(t) => {
  let el = document.getElementById('__cap');
  if (!el) {
    el = document.createElement('div'); el.id = '__cap';
    Object.assign(el.style, {position:'fixed', left:'50%', bottom:'24px', transform:'translateX(-50%)', zIndex:99999,
      maxWidth:'1100px', padding:'12px 22px', borderRadius:'12px', background:'rgba(8,16,22,.86)', color:'#fff',
      font:'600 21px/1.45 Assistant, Arial, sans-serif', direction:'rtl', textAlign:'center',
      boxShadow:'0 6px 24px rgba(0,0,0,.35)', border:'1px solid rgba(79,193,201,.6)'});
    document.body.appendChild(el);
  }
  el.textContent = t; el.style.display = t ? 'block' : 'none';
}
"""


def dur(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def find_marks(video: Path, n: int) -> dict[int, float]:
    """First video time at which the corner square shows each screen's color."""
    fps = 25
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf",
                          f"fps={fps},crop=4:4:6:{H - 10},scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    found: dict[int, float] = {}
    for k in range(len(raw) // 3):
        px = raw[3 * k:3 * k + 3]
        best = min(range(min(n, len(MARK))), key=lambda i: sum((px[j] - MARK[i][j]) ** 2 for j in range(3)))
        if sum((px[j] - MARK[best][j]) ** 2 for j in range(3)) < 3 * 60 ** 2 and best not in found:
            if not found or best == max(found) + 1:
                found[best] = k / fps
    return found


def main() -> None:
    OUT.mkdir(exist_ok=True)
    tmp = OUT / "_raw"
    shutil.rmtree(tmp, ignore_errors=True)
    clips = {f.stem: f for f in VO.glob("*.mp3")} if VO.exists() else {}
    lengths = {k: dur(v) for k, v in clips.items()}
    marks: list[tuple[str, float]] = []

    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(tmp),
                            record_video_size={"width": W, "height": H}, locale="he-IL")
        pg = ctx.new_page()
        t0 = time.monotonic()  # the recording starts with the page
        state = {"id": None, "start": 0.0}

        def now() -> float:
            return time.monotonic() - t0

        def hold() -> None:
            """Wait until the current screen's narration has finished."""
            if state["id"]:
                left = state["start"] + lengths.get(state["id"], 0) + GAP - now()
                if left > 0:
                    pg.wait_for_timeout(int(left * 1000))

        def seg(sid: str, caption: str) -> None:
            hold()
            pg.evaluate(CAPTION_JS, caption)
            r, g, bl = MARK[len(marks) % len(MARK)]
            pg.evaluate(MARK_JS, f"rgb({r},{g},{bl})")
            state.update(id=sid, start=now())
            marks.append((sid, state["start"]))

        def to(sel: str) -> None:
            pg.evaluate("s => document.querySelector(s).scrollIntoView({behavior:'smooth', block:'center'})", sel)
            pg.wait_for_timeout(900)

        pg.goto(BASE)
        pg.wait_for_selector("#anomList li", timeout=30000)
        pg.wait_for_timeout(1200)

        seg("s00_problem", "הבעיה: שעות בשבוע על אקסל ונהלים כדי להחליט מתי לנקות ממברנות.")

        seg("s01_intro", "ים וגלים אמיתיים מ-Open-Meteo. המתקן מדומה. הכלים קוראים בלבד.")
        pg.wait_for_timeout(9000)
        to("#twin")

        seg("s02_twin", "שלוש חריגות שזוהו בקוד: נצילות משאבה, סטיית חיישן, אירוע עכירות.")
        box = pg.locator("#twin").bounding_box()
        if box:
            cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
            pg.mouse.move(cx, cy); pg.mouse.down()
            for i in range(40):
                pg.mouse.move(cx + i * 7, cy + (i % 10)); pg.wait_for_timeout(40)
            pg.mouse.up()
        pg.wait_for_timeout(1500)
        pg.evaluate("() => window.Twin && Twin.select('pumpA')")
        pg.wait_for_timeout(5500)
        to("#anomList")

        seg("s03_chart", "ספיקה מתוקנת ל-25 מעלות.")
        to("#npfChart")

        seg("s04_forecast", "חיזוי ניקוי CIP. Backtest: כ-2.5 ימים בקו שמתלכלך מהר. בקו האיטי לא שמיש.")
        to("#forecasts")

        seg("s04b_business", "זיכיון, היתר ועלות: ייצור מול התחייבות, תמלחת מול ההיתר, ותקלה בשקלים (תעריף לדוגמה).")
        to("#business")
        pg.wait_for_timeout(4000)

        seg("s05_ask", "שאל את המתקן: Claude בוחר כלים, הכלים מחזירים מספרים.")
        pg.evaluate("window.scrollTo({top:0, behavior:'smooth'})"); pg.wait_for_timeout(700)
        pg.select_option("#loginUser", "dana"); pg.fill("#loginPin", "1111"); pg.wait_for_timeout(500)
        pg.click("#loginForm button[type=submit]"); pg.wait_for_timeout(1800)
        to("#askForm")
        pg.fill("#q", "למה האנרגיה בקו A עלתה?"); pg.wait_for_timeout(900)
        pg.click("#askBtn")
        seg("s05b_wait", "זמן תגובה אמיתי, בלי עריכה.")
        pg.wait_for_selector("#answer .txt, #answer .err-box", timeout=120000)

        seg("s06_answer", "תשובה עם סעיף בנוהל, הכלים שנקראו, והעלות.")
        to("#answer")
        pg.wait_for_timeout(5000)
        to("#costBox")

        seg("s07_approve", "ה-AI רק מציע. מהנדס אחר מאשר. מי שהציע לא יכול לאשר.")
        to("#anomList")
        btn = pg.locator("#anomList [data-wo]").first
        if btn.count():
            btn.click(); pg.wait_for_timeout(1500)
        pg.evaluate("window.scrollTo({top:0, behavior:'smooth'})"); pg.wait_for_timeout(700)
        pg.click("#logoutBtn"); pg.wait_for_timeout(900)
        pg.select_option("#loginUser", "eiliya"); pg.fill("#loginPin", "2222")
        pg.click("#loginForm button[type=submit]"); pg.wait_for_timeout(1800)
        to("#woList")
        ok = pg.locator("#woList [data-ok]").first
        if ok.count():
            ok.click(); pg.wait_for_timeout(1500)

        seg("s08_audit", "יומן ביקורת עם שרשרת hash. עצירת חירום: כל מפעיל עוצר, רק מהנדס מפעיל מחדש.")
        to("#auditTbl")
        pg.wait_for_timeout(7000)
        to("#killBtn")

        seg("s09_impl", "25 תרחישים, 3 ריצות, שופט נפרד. מחלוקת בתרחיש קריטי עוצרת את השער לבדיקת אדם.")
        pg.goto(BASE + "/static/implementation.html"); pg.wait_for_timeout(400)
        pg.evaluate(CAPTION_JS, "25 תרחישים, 3 ריצות, שופט נפרד. מחלוקת בתרחיש קריטי עוצרת את השער לבדיקת אדם.")
        r, g, bl = MARK[(len(marks) - 1) % len(MARK)]
        pg.evaluate(MARK_JS, f"rgb({r},{g},{bl})")
        pg.wait_for_timeout(4600)
        pg.evaluate("() => { const g = document.querySelector('.gate'); if (g) g.scrollIntoView({behavior:'smooth', block:'center'}); }")

        seg("s10_close", "עותק לקריאה בלבד של ה-Historian, מקרה שימוש אחד, ומדידה של לפני ואחרי.")
        pg.evaluate("window.scrollTo({top: document.body.scrollHeight, behavior:'smooth'})")
        hold()

        pg.set_content(END_SLIDE)
        pg.wait_for_timeout(300)
        seg("s11_end", "")
        hold()
        pg.wait_for_timeout(1200)
        pg.evaluate(CAPTION_JS, "")
        pg.wait_for_timeout(800)
        total = now()

        video = pg.video.path()
        ctx.close(); b.close()

    mp4 = OUT / "plant_copilot_demo.mp4"
    seen = find_marks(video, len(marks))
    marks = [(sid, seen.get(i, t)) for i, (sid, t) in enumerate(marks)]
    used = [(sid, t) for sid, t in marks if sid in clips]
    if used:
        inputs, filters = [], []
        for i, (sid, t) in enumerate(used, start=1):
            inputs += ["-i", str(clips[sid])]
            ms = int(t * 1000)
            filters.append(f"[{i}:a]adelay={ms}|{ms},volume=1.0[a{i}]")
        mix = "".join(f"[a{i}]" for i in range(1, len(used) + 1))
        fc = ";".join(filters) + f";{mix}amix=inputs={len(used)}:normalize=0,apad[aout]"
        vdur = dur(video)
        end = max(vdur, used[-1][1] + lengths[used[-1][0]] + 1.0)
        fc = (f"[0:v]delogo=x=2:y={H - 14}:w=12:h=12,tpad=stop_mode=clone:stop_duration={end - vdur + 0.1:.2f}[vout];" + fc)
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), *inputs, "-filter_complex", fc,
               "-map", "[vout]", "-map", "[aout]", "-t", f"{end:.2f}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-crf", "23", "-preset", "medium", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(mp4)]
    else:
        cmd = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-c:v", "libx264", "-pix_fmt", "yuv420p",
               "-crf", "23", "-preset", "medium", "-movflags", "+faststart", str(mp4)]
    subprocess.run(cmd, check=True)
    (OUT / "marks.json").write_text(json.dumps({"marks": marks, "total": total}, indent=1), encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    print("saved", mp4, f"{total:.0f}s", "narrated" if used else "silent")


if __name__ == "__main__":
    sys.exit(main())
