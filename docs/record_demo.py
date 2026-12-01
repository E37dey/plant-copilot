"""Record the narrated demo video: every click happens on the word that describes it.

  1. start the dashboard with a hand-driven clock, demo controls and a clean state:
       PLANT_TICKER=0 PLANT_DEMO_CONTROLS=1 python -m plant_copilot web
     (no work orders yet, so the agents act on camera when the clock is moved a day)
  2. python docs/video/make_cues.py   (once per new narration: word times from Whisper)
  3. python docs/record_demo.py       ->  docs/video/plant_copilot_demo.mp4

Narration: docs/video/narration.json, one clip per scene in docs/video/vo/<id>.mp3 (EILIYA, the
author's ElevenLabs voice). A scene starts when the previous clip ends (+GAP). Inside a scene each
action waits for its cue word (docs/video/cues.json), so the screen moves with the voice.
A corner color square marks each scene start; ffmpeg lays each clip where the video shows it.
One real assistant question is asked (a cent or two).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8600"
HERE = Path(__file__).resolve().parent
OUT = HERE / "video"
VO = OUT / "vo"
W, H = 1440, 900
GAP = 0.35   # pause between scenes, seconds
LEAD = 0.25  # act this much before the cue word, so the movement lands on it
MAX_GAP = 0.6  # longer silences between scenes are cut out of the video
MARK = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255), (0, 255, 255),
        (255, 128, 0), (128, 0, 255), (0, 128, 64), (200, 50, 100), (128, 128, 0), (60, 200, 120),
        (128, 64, 0), (0, 96, 160), (255, 160, 200)]

ROOT = HERE.parent
_EV = json.loads((ROOT / "evals" / "results.json").read_text(encoding="utf-8"))
_BL = json.loads((ROOT / "evals" / "blind_test.json").read_text(encoding="utf-8"))
END_SLIDE = f"""<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;700;800&family=IBM+Plex+Mono:wght@500&display=swap" rel="stylesheet">
<style>body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#0A1116;color:#DCE8EE;
font-family:Heebo,Arial,sans-serif}} .w{{text-align:center;max-width:1150px}} h1{{font-size:52px;margin:0;font-weight:800}}
h1 span{{color:#3FC8D4}} .sub{{font-size:26px;color:#7F97A3;margin:10px 0 40px}} .row{{display:flex;gap:24px;justify-content:center;margin-bottom:40px}}
.t{{border:1px solid #1F3340;border-radius:14px;padding:16px 24px;min-width:240px;background:#101A21}} .t b{{display:block;font-size:38px;color:#3FC8D4}}
.t span{{font-size:19px;color:#7F97A3}} .name{{font-size:32px;font-weight:700}} .url{{font-family:'IBM Plex Mono',monospace;font-size:24px;color:#3FC8D4;direction:ltr;margin-top:8px}}</style></head>
<body><div class="w"><h1>Plant Copilot <span>· החלטות, סוכנים, ואדם שמאשר</span></h1>
<div class="sub">נתוני ים אמיתיים, מתקן מדומה, קריאה בלבד</div>
<div class="row"><div class="t"><b>3 סוכנים</b><span>תדריך, טיוטת הזמנה, מבקר</span></div>
<div class="t"><b><bdi dir="ltr">{" / ".join(f"{round(x*100)}%" for x in _EV.get("pass_rates", [_EV["pass_rate"]]))}</bdi></b><span>{len(_EV['results'])} תרחישים × 3, שופט נפרד</span></div>
<div class="t"><b>{_BL['detected']}/{_BL['runs']}</b><span>תקלות לא מוכרות, מבחן עיוור</span></div></div>
<div class="name">איליה נודלמן</div><div class="url">github.com/E37dey/plant-copilot</div>
<div style="margin-top:24px;font-size:17px;color:#7F97A3">הקריינות בקול שלי, משוכפל ב-ElevenLabs.</div></div></body></html>"""

MARK_JS = """(c) => { let m = document.getElementById('__mark');
  if (!m) { m = document.createElement('div'); m.id = '__mark';
    Object.assign(m.style, {position:'fixed', left:'4px', bottom:'4px', width:'8px', height:'8px', zIndex:100000});
    document.body.appendChild(m); }
  m.style.background = c; }"""
CAPTION_JS = """(t) => { let el = document.getElementById('__cap');
  if (!el) { el = document.createElement('div'); el.id = '__cap';
    Object.assign(el.style, {position:'fixed', left:'50%', bottom:'22px', transform:'translateX(-50%)', zIndex:99999,
      maxWidth:'1100px', padding:'10px 20px', borderRadius:'12px', background:'rgba(8,16,22,.88)', color:'#fff',
      font:'600 20px/1.45 Heebo, Arial, sans-serif', direction:'rtl', textAlign:'center',
      boxShadow:'0 6px 24px rgba(0,0,0,.35)', border:'1px solid rgba(63,200,212,.6)'});
    document.body.appendChild(el); }
  el.textContent = t; el.style.display = t ? 'block' : 'none'; }"""
SPOT_JS = """(sel) => { const el = document.querySelector(sel); if (!el) return false;
  el.scrollIntoView({behavior:'smooth', block:'center'});
  el.style.transition = 'box-shadow .35s'; el.style.boxShadow = '0 0 0 3px #3FC8D4, 0 0 26px rgba(63,200,212,.55)';
  setTimeout(() => { el.style.boxShadow = ''; }, 2800); return true; }"""
SLIDE_JS = """async ([sel, to, ms]) => { const r = document.querySelector(sel); if (!r) return;
  const from = +r.value, n = 18;
  for (let i = 1; i <= n; i++) { r.value = Math.round(from + (to - from) * i / n);
    r.dispatchEvent(new Event('input', {bubbles: true})); await new Promise(z => setTimeout(z, ms / n)); } }"""


def dur(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def find_marks(video: Path, n: int) -> dict[int, float]:
    """First video time at which the corner square shows each scene's color."""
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


def warm() -> None:
    """First calls after a server start are slow (models, caches). Make them before recording."""
    import urllib.request

    req = urllib.request.Request(BASE + "/api/login", data=json.dumps({"user": "noa", "pin": "4444"}).encode(),
                                 headers={"Content-Type": "application/json"})
    tok = json.load(urllib.request.urlopen(req, timeout=60))["token"]
    for u in ("status", "anomalies?days=45", "decisions", "forecast/A", "forecast/B", "business", "agents",
              "trend?metric=npf_pct&train=B&days=21", "production?days=7", "procurement", "ops"):
        urllib.request.urlopen(urllib.request.Request(BASE + "/api/" + u, headers={"Authorization": "Bearer " + tok}),
                               timeout=120).read()


def _norm(s: str) -> str:
    return re.sub(r"[^\w]", "", s)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    tmp = OUT / "_raw"
    shutil.rmtree(tmp, ignore_errors=True)
    clips = {f.stem: f for f in VO.glob("*.mp3")} if VO.exists() else {}
    lengths = {k: dur(v) for k, v in clips.items()}
    cues = json.loads((OUT / "cues.json").read_text(encoding="utf-8")) if (OUT / "cues.json").exists() else {}
    texts = {s["id"]: s["text"] for s in json.loads((OUT / "narration.json").read_text(encoding="utf-8"))["segments"]}
    marks: list[tuple[str, float]] = []
    missed: list[str] = []

    def cue_time(sid: str, word: str, after: float) -> float:
        """Start of the first spoken word containing `word`, after time `after` in the clip."""
        for w in cues.get(sid, {}).get("words", []):
            if w["t"] >= after - 0.01 and _norm(word) in _norm(w["w"]):
                return w["t"]
        txt = texts.get(sid, "")  # fallback: the word's place in the text, scaled to the clip
        i = txt.find(word)
        missed.append(f"{sid}:{word}")
        return max(after, lengths.get(sid, 0) * (i / max(1, len(txt)))) if i >= 0 else after

    warm()
    with sync_playwright() as p:
        # the 3D view needs the GPU: in software rendering the whole page lags behind the narration
        b = p.chromium.launch(args=["--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11",
                                    "--enable-gpu-rasterization"])
        ctx = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(tmp),
                            record_video_size={"width": W, "height": H}, locale="he-IL")
        pg = ctx.new_page()
        pg.on("dialog", lambda d: d.dismiss())
        t0 = time.monotonic()
        state = {"id": None, "start": 0.0, "cap": "", "pos": 0.0}

        def now() -> float:
            return time.monotonic() - t0

        def hold() -> None:
            if state["id"]:
                left = state["start"] + lengths.get(state["id"], 0) + GAP - now()
                if left > 0:
                    pg.wait_for_timeout(int(left * 1000))

        def remark() -> None:  # after a page load the caption and the corner square are gone
            r, g, bl = MARK[(len(marks) - 1) % len(MARK)]
            pg.evaluate(MARK_JS, f"rgb({r},{g},{bl})")
            pg.evaluate(CAPTION_JS, state["cap"])

        def scene(sid: str, caption: str) -> None:
            hold()
            state["cap"] = caption
            pg.evaluate(CAPTION_JS, caption)
            r, g, bl = MARK[len(marks) % len(MARK)]
            pg.evaluate(MARK_JS, f"rgb({r},{g},{bl})")
            state.update(id=sid, start=now(), pos=0.0)
            marks.append((sid, state["start"]))

        def on(word: str) -> None:
            """Wait until the cue word of the current scene is about to be spoken."""
            t = cue_time(state["id"], word, state["pos"])
            state["pos"] = t + 0.01
            left = state["start"] + t - LEAD - now()
            if left > 0:
                pg.wait_for_timeout(int(left * 1000))

        def spot(sel: str) -> None:
            pg.evaluate(SPOT_JS, sel)

        def login(user: str, pin: str) -> None:
            pg.evaluate("""async ([u, p]) => {  // switch user in place (a new sign-in replaces the session)
              document.getElementById('loginUser').value = u; document.getElementById('loginPin').value = p;
              document.getElementById('loginForm').requestSubmit(); }""", [user, pin])

        pg.goto(BASE)
        pg.wait_for_selector("#gate:not([hidden])", timeout=60000)
        pg.wait_for_timeout(800)

        # 0. the problem, then the sign-in gate
        scene("s00_problem", "כניסה לפי תפקיד")
        on("בכניסה")
        pg.select_option("#gateUser", "dana"); pg.type("#gatePin", "1111", delay=140)
        pg.click("#gateForm button[type=submit]")
        pg.wait_for_selector("#decisions .dec", timeout=30000)

        # 1. decisions next to the plant; the camera flies to the pump
        scene("s01_decisions", "החלטות, ולידן המתקן")
        on("החלטות"); spot(".card.decide")
        on("המתקן"); spot(".card.twin")
        on("לוחץ"); pg.click("#dec_pump_A .why")
        on("אפשרויות"); spot("#dec_pump_A .opts")
        on("ממליצה"); spot("#dec_pump_A .opt.rec")

        # 2. what-if: the marker moves on the chart, then a person picks an option
        scene("s02_whatif", "ומה אם")
        on("בקו"); pg.evaluate("() => document.querySelector('#dec_cip_B').scrollIntoView({behavior:'smooth', block:'center'})")
        on("המקווקו"); spot("#dec_cip_B .dec-chart")
        sl = "#dec_cip_B .whatif input"
        due = pg.evaluate(f"() => +document.querySelector('{sl}').value")
        on("מזיז"); pg.evaluate(SLIDE_JS, [sl, due + 9, 1300])
        on("מתנגש")
        top = pg.evaluate(f"() => +document.querySelector('{sl}').max")
        pg.evaluate(SLIDE_JS, [sl, top - 4, 1500])
        on("בוחר"); pg.evaluate(SLIDE_JS, [sl, due, 700])
        pg.click("#dec_cip_B .opt.rec [data-pick]")

        # 3. agents act while the plant clock runs hour by hour
        scene("s03_agents", "סוכנים ואוטומציות")
        on("הסוכנים")
        pg.evaluate("() => { document.querySelector('.card.agents').scrollIntoView({block:'start'}); window.scrollBy(0, -120); }")
        on("יממה"); pg.click("#advBtn")
        on("ההזמנות"); pg.wait_for_selector(".fe.a-wo_drafter", timeout=20000); spot(".fe.a-wo_drafter")
        on("המבקר"); spot("#pipe")
        on("התדריך"); pg.wait_for_selector(".fe.a-shift_briefer", timeout=20000); spot(".fe.a-shift_briefer")

        # 4. a different engineer approves; the pipeline closes
        scene("s04_approve", "אדם מאשר")
        on("לתיבת"); pg.evaluate("window.scrollTo({top:0, behavior:'smooth'})"); spot("#decisions .dec")
        on("נכנס"); login("yossi", "3333")
        on("ומאשר")
        pg.wait_for_selector("#decisions [data-ok]", timeout=10000)
        pg.evaluate("() => document.querySelector('#decisions [data-ok]').scrollIntoView({behavior:'smooth', block:'center'})")
        pg.wait_for_timeout(350); pg.click("#decisions [data-ok]")
        on("נסגר")
        pg.evaluate("() => { document.querySelector('.card.agents').scrollIntoView({block:'start'}); window.scrollBy(0, -120); }")
        spot("#pipe")

        # 5. security and AI governance
        scene("s05_security", "אבטחה וממשל AI")
        on("סוכן"); spot(".ag-roster")
        on("ביומן"); spot(".card.audit")
        on("הדף"); pg.goto(BASE + "/static/governance.html"); remark()
        on("נתיב"); spot("#flow figure")
        on("כרטיס"); pg.evaluate("document.getElementById('register').scrollIntoView({behavior:'smooth'})")

        # 6. ask in Hebrew
        scene("s06_ask", "שאלה בעברית")
        pg.goto(BASE); pg.wait_for_selector("#askForm", timeout=20000); remark()
        on("לשאול"); spot("#askForm")
        pg.fill("#q", "מתי קו B יצטרך ניקוי, ולמה?")
        on("פשוטה"); pg.click("#askBtn")
        scene("s06b_wait", "זמן אמיתי, בלי עריכה")
        spot("#answer")
        hold()
        pg.wait_for_selector("#answer .txt, #answer .err-box", timeout=120000)
        scene("s07_answer", "תשובה, כלים ועלות")
        on("התשובה"); spot("#answer")
        on("והעלות"); pg.evaluate("() => { document.querySelector('details.more').open = true; }"); spot("#costBox")

        # 8. learn while using
        scene("s08_learn", "ללמוד תוך כדי שימוש")
        on("סיור"); pg.evaluate("window.scrollTo({top:0}); Tour.start(); Tour.go(1)")
        on("בתרשימים")
        pg.evaluate("Tour.end()")
        pg.goto(BASE + "/static/architecture.html"); remark()
        on("עובד"); pg.evaluate("document.getElementById('auto').scrollIntoView({behavior:'smooth'})")

        # 9. how it is tested
        scene("s09_tests", "איך בודקים")
        on("בדקתי"); pg.evaluate("document.getElementById('tests').scrollIntoView({behavior:'smooth'})")

        # 10. how to start
        scene("s10_close", "איך מתחילים")
        on("ואיך"); pg.goto(BASE + "/static/implementation.html"); remark()
        pg.evaluate("window.scrollTo({top: 600, behavior:'smooth'})")
        hold()

        pg.set_content(END_SLIDE)
        pg.wait_for_timeout(250)
        scene("s11_end", "")
        hold()
        pg.wait_for_timeout(1500)
        total = now()
        video = pg.video.path()
        ctx.close(); b.close()

    mp4 = OUT / "plant_copilot_demo.mp4"
    seen = find_marks(video, len(marks))
    marks = [(sid, seen.get(i, t)) for i, (sid, t) in enumerate(marks)]
    off = max(0.0, marks[0][1] - 0.4)  # cut the page load and sign-in before the first scene
    marks = [(sid, t - off) for sid, t in marks]
    vdur = dur(video) - off
    # silence between scenes (a page still loading, a click still finishing): keep a short beat of the old
    # screen and cut the rest of the video, then move the later clips back by what was cut
    keep, cur, shift, prev_end, shifted = [], 0.0, 0.0, None, []
    for sid, t in marks:
        if prev_end is not None and t - prev_end > MAX_GAP:
            a, b = prev_end + 0.25, t - 0.1
            keep.append((cur, a)); shift += b - a; cur = b
        shifted.append((sid, t - shift))
        prev_end = t + lengths.get(sid, 0)
    keep.append((cur, vdur))
    marks = shifted
    used = [(sid, t) for sid, t in marks if sid in clips]
    inputs, filters = [], []
    for i, (sid, t) in enumerate(used, start=1):
        inputs += ["-i", str(clips[sid])]
        ms = int(t * 1000)
        filters.append(f"[{i}:a]adelay={ms}|{ms}[a{i}]")
    mix = "".join(f"[a{i}]" for i in range(1, len(used) + 1))
    fc = ";".join(filters) + f";{mix}amix=inputs={len(used)}:normalize=0,apad[aout]"
    segs = "".join(f"[0:v]trim=start={a:.3f}:end={b:.3f},setpts=PTS-STARTPTS[s{k}];" for k, (a, b) in enumerate(keep))
    vlen = sum(b - a for a, b in keep)
    end = max(vlen, used[-1][1] + lengths[used[-1][0]] + 1.0)
    fc = (segs + "".join(f"[s{k}]" for k in range(len(keep))) + f"concat=n={len(keep)}:v=1:a=0[vc];"
          f"[vc]delogo=x=2:y={H - 14}:w=12:h=12,tpad=stop_mode=clone:stop_duration={end - vlen + 0.1:.2f}[vout];" + fc)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{off:.2f}", "-i", str(video), *inputs, "-filter_complex", fc,
                    "-map", "[vout]", "-map", "[aout]", "-t", f"{end:.2f}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "22", "-preset", "medium", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(mp4)],
                   check=True)
    (OUT / "marks.json").write_text(json.dumps({"marks": marks, "total": total, "cues_missed": missed}, indent=1,
                                               ensure_ascii=False), encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    print("saved", mp4, f"{end:.0f}s", f"cut {shift:.1f}s of waiting", "cues missed:", missed or "none")


if __name__ == "__main__":
    sys.exit(main())
