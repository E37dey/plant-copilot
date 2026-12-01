"""Record the narrated Hub video: every action happens on the word that describes it.

  1. start the dashboard with a hand-driven clock and demo controls, and reset the demo
     (no work orders yet, so the agents act on camera when the clock is moved a day):
       PLANT_TICKER=0 PLANT_DEMO_CONTROLS=1 PLANT_CMMS=demo python -m plant_copilot web 8600
  2. python docs/video/make_cues.py hub      (once per new narration: word times from Whisper)
  3. python docs/record_hub_vo.py            ->  docs/video/hub_narrated.mp4

Narration: docs/video/hub/narration.json, one clip per scene in docs/video/hub/vo/<id>.mp3
(EILIYA, the author's ElevenLabs voice). A scene starts when the previous clip ends (+GAP).
Inside a scene each action waits for its cue word, so the screen moves with the voice.
A visible cursor glides to every target and a ring marks it, so the picture is never still.
One real documents question is asked (a fraction of a cent).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8600"
ROOT = Path(__file__).resolve().parent.parent
HUB = ROOT / "docs" / "video" / "hub"
OUT = ROOT / "docs" / "video"
W, H = 1920, 1080
GAP = 0.35
LEAD = 0.3
MAX_GAP = 0.6
MARK = [(255, 0, 0), (0, 255, 0), (0, 0, 255), (255, 255, 0), (255, 0, 255), (0, 255, 255), (255, 128, 0),
        (128, 0, 255), (0, 128, 64), (200, 50, 100), (128, 128, 0), (60, 200, 120), (128, 64, 0), (0, 96, 160),
        (255, 160, 200)]

_EV = json.loads((ROOT / "evals" / "results.json").read_text(encoding="utf-8"))
END_SLIDE = f"""<!doctype html><html lang="he" dir="rtl"><head><meta charset="utf-8">
<link href="https://fonts.googleapis.com/css2?family=Heebo:wght@400;700;800&family=IBM+Plex+Mono:wght@500&display=swap" rel="stylesheet">
<style>body{{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#071321;color:#F8FAFC;
font-family:Heebo,Arial,sans-serif}} .w{{text-align:center;max-width:1400px}} h1{{font-size:64px;margin:0;font-weight:800}}
h1 span{{color:#06B6D4}} .sub{{font-size:30px;color:#94A3B8;margin:12px 0 46px}} .row{{display:flex;gap:26px;justify-content:center;margin-bottom:46px}}
.t{{border:1px solid #24445C;border-radius:16px;padding:20px 28px;min-width:260px;background:#0D1C2D}} .t b{{display:block;font-size:44px;color:#06B6D4}}
.t span{{font-size:21px;color:#94A3B8}} .w{{animation:zoom 11s ease-out forwards}} .t{{opacity:0;animation:up .8s ease-out forwards}}
.t:nth-child(1){{animation-delay:.6s}} .t:nth-child(2){{animation-delay:1.6s}} .t:nth-child(3){{animation-delay:2.6s}} .name,.url{{opacity:0;animation:up .8s ease-out 3.8s forwards}}
@keyframes zoom{{from{{transform:scale(.96)}}to{{transform:scale(1.04)}}}} @keyframes up{{from{{opacity:0;transform:translateY(24px)}}to{{opacity:1;transform:none}}}} .name{{font-size:36px;font-weight:700}} .url{{font-family:'IBM Plex Mono',monospace;font-size:26px;color:#06B6D4;direction:ltr;margin-top:8px}}</style></head>
<body><div class="w"><h1>AI Intelligence Hub <span>· אדם מחליט, AI מכין</span></h1>
<div class="sub">אבטיפוס עצמאי לראיון · נתוני הדגמה סינתטיים · קריאה בלבד מהמתקן</div>
<div class="row"><div class="t"><b>15 מסכים</b><span>מנהלים, תפעול, רכש, משפטי, ממשל</span></div>
<div class="t"><b>8 רכיבי AI</b><span>3 סוכנים, כל אחד עם כלים סגורים</span></div>
<div class="t"><b><bdi dir="ltr">{" / ".join(f"{round(x * 100)}%" for x in _EV.get("pass_rates", [_EV["pass_rate"]]))}</bdi></b><span>eval: {len(_EV['results'])} תרחישים × 3</span></div></div>
<div class="name">איליה נודלמן</div><div class="url">github.com/E37dey/plant-copilot</div>
<div style="margin-top:26px;font-size:19px;color:#94A3B8">הקריינות בקול שלי, משוכפל ב-ElevenLabs.</div></div></body></html>"""

OVERLAY_JS = """() => {
  if (document.getElementById('__cur')) return;
  const c = document.createElement('div'); c.id = '__cur';
  c.innerHTML = '<svg width="30" height="30" viewBox="0 0 24 24"><path d="M4 2l16 9-7 2-3 7z" fill="#fff" stroke="#071321" stroke-width="1.4"/></svg>';
  Object.assign(c.style, {position:'fixed', left:(innerWidth/2)+'px', top:(innerHeight/2)+'px', zIndex:100001, pointerEvents:'none',
    transition:'left .7s cubic-bezier(.4,.1,.2,1), top .7s cubic-bezier(.4,.1,.2,1)', filter:'drop-shadow(0 2px 6px rgba(0,0,0,.6))'});
  document.body.appendChild(c);
  const st = document.createElement('style'); st.textContent = '@keyframes __rip{from{transform:translate(-50%,-50%) scale(.3);opacity:.9}to{transform:translate(-50%,-50%) scale(2.4);opacity:0}}'
    + 'html,body{overflow-x:hidden !important} .main{will-change:transform}'
    + '.__ring{outline:3px solid #06B6D4 !important;outline-offset:4px;box-shadow:0 0 0 8px rgba(6,182,212,.18),0 0 34px rgba(6,182,212,.5) !important;transition:outline-color .3s}';
  document.head.appendChild(st);
  window.__lastGlide = Date.now();
  setInterval(() => {  // the cursor never freezes: a small drift when no action moved it lately
    if (Date.now() - window.__lastGlide < 1300) return;
    const k = document.getElementById('__cur'); if (!k) return;
    const x = parseFloat(k.style.left) || innerWidth / 2, y = parseFloat(k.style.top) || innerHeight / 2;
    k.style.transition = 'left 1.1s ease-in-out, top 1.1s ease-in-out';
    k.style.left = Math.max(40, Math.min(innerWidth - 40, x + (Math.random() - .5) * 70)) + 'px';
    k.style.top = Math.max(40, Math.min(innerHeight - 40, y + (Math.random() - .5) * 46)) + 'px';
  }, 1100);
}"""
GLIDE_JS = """(sel) => { const el = typeof sel === 'string' ? document.querySelector(sel) : sel; if (!el) return false;
  el.scrollIntoView({behavior:'smooth', block:'center', inline:'nearest'});
  window.__lastGlide = Date.now();
  setTimeout(() => { const r = el.getBoundingClientRect(), c = document.getElementById('__cur');
    if (c) { c.style.transition = 'left .7s cubic-bezier(.4,.1,.2,1), top .7s cubic-bezier(.4,.1,.2,1)';
      c.style.left = (r.left + Math.min(r.width * .5, 220)) + 'px'; c.style.top = (r.top + Math.min(r.height * .5, 60)) + 'px'; }
    // the camera: a slow push toward what is being described, then back out
    const m = document.querySelector('.main'); if (m && m.contains(el)) {
      const mr = m.getBoundingClientRect();
      m.style.transformOrigin = (r.left + r.width / 2 - mr.left) + 'px ' + (r.top + r.height / 2 - mr.top + m.scrollTop) + 'px';
      m.style.transition = 'transform 2.6s cubic-bezier(.3,.1,.3,1)'; m.style.transform = 'scale(1.05)';
      clearTimeout(window.__ct); window.__ct = setTimeout(() => { m.style.transition = 'transform 2.4s ease-in-out'; m.style.transform = 'scale(1.0)'; }, 3000);
    } }, 260);
  document.querySelectorAll('.__ring').forEach(x => x.classList.remove('__ring'));
  el.classList.add('__ring'); clearTimeout(window.__rt); window.__rt = setTimeout(() => el.classList.remove('__ring'), 3200);
  return true; }"""
RIPPLE_JS = """() => { const c = document.getElementById('__cur'); if (!c) return; const d = document.createElement('div');
  Object.assign(d.style, {position:'fixed', left:c.style.left, top:c.style.top, width:'46px', height:'46px', borderRadius:'50%',
    border:'3px solid #06B6D4', zIndex:100000, pointerEvents:'none', animation:'__rip .6s ease-out forwards'});
  document.body.appendChild(d); setTimeout(() => d.remove(), 700); }"""
MARK_JS = """(c) => { let m = document.getElementById('__mark');
  if (!m) { m = document.createElement('div'); m.id = '__mark';
    Object.assign(m.style, {position:'fixed', left:'4px', bottom:'4px', width:'8px', height:'8px', zIndex:100002}); document.body.appendChild(m); }
  m.style.background = c; }"""
CAPTION_JS = """(t) => { let el = document.getElementById('__cap');
  if (!el) { el = document.createElement('div'); el.id = '__cap';
    Object.assign(el.style, {position:'fixed', left:'50%', bottom:'26px', transform:'translateX(-50%)', zIndex:99999,
      padding:'10px 24px', borderRadius:'12px', background:'rgba(4,12,20,.86)', color:'#F8FAFC',
      font:'700 24px/1.4 Heebo, Arial, sans-serif', direction:'rtl', border:'1px solid rgba(6,182,212,.7)', boxShadow:'0 8px 28px rgba(0,0,0,.45)'});
    document.body.appendChild(el); }
  el.textContent = t; el.style.display = t ? 'block' : 'none'; }"""
SLIDE_JS = """async ([sel, to, ms]) => { const r = document.querySelector(sel); if (!r) return;
  const from = +r.value, n = 20;
  for (let i = 1; i <= n; i++) { r.value = Math.round(from + (to - from) * i / n);
    r.dispatchEvent(new Event('input', {bubbles: true})); await new Promise(z => setTimeout(z, ms / n)); } }"""


def dur(p: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def find_marks(video: Path, n: int) -> dict[int, float]:
    fps = 25
    raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(video), "-vf",
                          f"fps={fps},crop=4:4:6:{H - 10},scale=1:1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                         capture_output=True, check=True).stdout
    frames = []
    for k in range(len(raw) // 3):
        px = raw[3 * k:3 * k + 3]
        best = min(range(min(n, len(MARK))), key=lambda i: sum((px[j] - MARK[i][j]) ** 2 for j in range(3)))
        frames.append(best if sum((px[j] - MARK[best][j]) ** 2 for j in range(3)) < 3 * 60 ** 2 else -1)
    found: dict[int, float] = {}
    pos = 0
    for i in range(min(n, len(MARK))):  # each mark in order: its first frame after the previous mark, held 3 frames
        for k in range(pos, len(frames) - 2):
            if frames[k] == frames[k + 1] == frames[k + 2] == i:
                found[i] = k / fps; pos = k + 1
                break
    return found


def _norm(s: str) -> str:
    return re.sub(r"[^\w]", "", s)


def warm() -> None:
    """First calls after a server start are slow. Make them before recording. The documents question is asked once
    as the engineer who records, so on camera it comes from the 30-minute answer cache and does not wait on the model."""
    rq = urllib.request.Request(BASE + "/api/login", data=json.dumps({"user": "yossi", "pin": "3333"}).encode(),
                                headers={"Content-Type": "application/json"})
    eng = json.load(urllib.request.urlopen(rq, timeout=60))["token"]
    urllib.request.urlopen(urllib.request.Request(BASE + "/api/docs/ask", data=json.dumps({"question": "מהן דרישות הבדיקה של משאבה P-101?"}).encode("utf-8"),
                                                  headers={"Content-Type": "application/json", "Authorization": "Bearer " + eng}), timeout=120).read()
    req = urllib.request.Request(BASE + "/api/login", data=json.dumps({"user": "noa", "pin": "4444"}).encode(),
                                 headers={"Content-Type": "application/json"})
    tok = json.load(urllib.request.urlopen(req, timeout=60))["token"]
    for u in ("exec", "status", "business", "agents", "agents/center", "governance", "ops", "audit?n=200", "portfolio",
              "legal", "roi", "docs", "equipment/pump/A", "procurement/score?rfq=RFQ-2026-031"):
        try:
            urllib.request.urlopen(urllib.request.Request(BASE + "/api/" + u, headers={"Authorization": "Bearer " + tok}), timeout=120).read()
        except Exception:
            pass


def main() -> None:
    tmp = OUT / "_raw_vo"
    shutil.rmtree(tmp, ignore_errors=True)
    clips = {f.stem: f for f in (HUB / "vo").glob("*.mp3")}
    lengths = {k: dur(v) for k, v in clips.items()}
    cues = json.loads((HUB / "cues.json").read_text(encoding="utf-8"))
    texts = {s["id"]: s["text"] for s in json.loads((HUB / "narration.json").read_text(encoding="utf-8"))["segments"]}
    marks: list[tuple[str, float]] = []
    missed: list[str] = []

    def cue_time(sid: str, word: str, after: float) -> float:
        for w in cues.get(sid, {}).get("words", []):
            if w["t"] >= after - 0.01 and _norm(word) in _norm(w["w"]):
                return w["t"]
        txt = texts.get(sid, "")
        i = txt.find(word)
        missed.append(f"{sid}:{word}")
        return max(after, lengths.get(sid, 0) * (i / max(1, len(txt)))) if i >= 0 else after

    warm()
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11", "--enable-gpu-rasterization"])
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

        def overlay() -> None:
            pg.evaluate(OVERLAY_JS)
            r, g, bl = MARK[(len(marks) - 1) % len(MARK)] if marks else (0, 0, 0)
            pg.evaluate(MARK_JS, f"rgb({r},{g},{bl})")
            pg.evaluate(CAPTION_JS, state["cap"])

        def scene(sid: str, caption: str) -> None:
            hold()
            state["cap"] = caption
            pg.evaluate(OVERLAY_JS)
            pg.evaluate(CAPTION_JS, caption)
            r, g, bl = MARK[len(marks) % len(MARK)]
            pg.evaluate(MARK_JS, f"rgb({r},{g},{bl})")
            state.update(id=sid, start=now(), pos=0.0)
            marks.append((sid, state["start"]))

        def on(word: str) -> None:
            t = cue_time(state["id"], word, state["pos"])
            state["pos"] = t + 0.01
            left = state["start"] + t - LEAD - now()
            if left > 0:
                pg.wait_for_timeout(int(left * 1000))

        def spot(sel: str) -> None:
            pg.evaluate(GLIDE_JS, sel)

        def click(sel: str, wait: int = 650) -> None:
            if pg.evaluate(GLIDE_JS, sel):
                pg.wait_for_timeout(wait)
                pg.evaluate(RIPPLE_JS)
                # a direct click: while the camera zoom animates, Playwright waits for the element to stop moving
                pg.evaluate("(s) => { const e = document.querySelector(s); if (e) e.click(); }", sel)

        def go(view: str) -> None:
            click(f'#nav a[data-v="{view}"]', 450)
            pg.wait_for_timeout(700)
            overlay()

        pg.goto(BASE)
        pg.wait_for_selector("#gate:not([hidden])", timeout=60000)
        pg.wait_for_timeout(600)

        # 0. what it is, then sign in as an engineer
        scene("h00_intro", "AI Intelligence Hub")
        pg.evaluate("() => { const g = document.querySelector('.gate-card'); g.style.transition = 'transform 11s ease-out'; g.style.transform = 'scale(1.12)'; }")
        on("מרכז"); spot(".gate-card")
        on("מלאכותית"); spot("#gateUser")
        on("נכנס")
        pg.select_option("#gateUser", "yossi"); pg.type("#gatePin", "3333", delay=120)
        pg.click("#gateForm button[type=submit]")
        pg.wait_for_selector("#execKpis .kpi", timeout=30000); pg.wait_for_timeout(400); overlay()

        # 1. executive picture
        scene("h01_exec", "תמונה ניהולית")
        on("ערך"); spot("#execKpis .kpi:nth-child(1)")
        on("החלטות"); spot("#execKpis .kpi:nth-child(3)")
        on("עלה"); spot("#execKpis .kpi:nth-child(5)")
        on("מחושב"); spot("#execKpis .kpi:nth-child(1) .kn")
        on("ובתובנות"); spot("#execInsights")
        on("במשאבה"); click("#execInsights li.alert a")
        pg.wait_for_timeout(600); overlay()

        # 2. predictive maintenance
        scene("h02_maint", "ניטור משאבה P-101")
        on("אותות"); spot("#pumpCharts")
        on("רעידות"); spot("#pumpStrip")
        on("בקוד"); spot("#pumpAlert")
        on("בדיקה"); spot("#pumpChk")

        # 3. digital twin
        scene("h03_twin", "תאום דיגיטלי")
        go("twin")
        on("מסומנת"); spot('#hotspots [data-eq="pumpA"]')
        on("לחיצה"); spot('#hotspots [data-eq="pumpA"]'); pg.wait_for_timeout(500); spot("#eqPanel")
        on("החיים"); spot("#eqPanel")

        # 4. agents act on plant time
        scene("h04_agents", "סוכנים לפי שעון המתקן")
        go("agents")
        click("#advBtn", 300)   # start the day right away: it takes longer than the sentence about it
        on("מריץ"); spot("#advBtn")
        on("ההזמנות"); spot('[data-agc="wo_drafter"]')   # the screen refreshes every simulated hour
        on("המבקר"); spot('[data-agc="wo_critic"]')
        on("בציר")
        for _ in range(80):  # let the simulated day finish before opening the drafter's run
            if pg.evaluate("!document.getElementById('advBtn').disabled"):
                break
            pg.wait_for_timeout(200)
        pg.wait_for_timeout(300)
        pg.evaluate("""() => { const li = [...document.querySelectorAll('#agRuns li')].find(l => /טיוטת הזמנה/.test(l.textContent));
          if (li) li.id = '__drun'; document.getElementById('agTimeline').closest('.card').scrollIntoView({block: 'start'}); }""")
        click("#__drun", 400); pg.wait_for_timeout(300); spot("#agTimeline")
        on("כלים"); spot("#agTimeline li:nth-child(3)")
        on("מודל"); spot("#agTimeline li:nth-child(5)")
        on("נבדק"); spot("#agTimeline li:nth-child(6)")

        # 5. a person approves
        scene("h05_approve", "אדם מאשר")
        go("approvals")
        on("הראיות"); spot(".ap .ap-grid")
        on("המבקר"); spot(".ap .checks")
        on("שלא"); spot(".ap .ap-steps")
        on("מאשר"); click('.ap [data-v="approve"]')
        on("ביומן"); spot("#apHist")

        # 6. documents with a source
        scene("h06_docs", "שאלה על המסמכים")
        go("eng")
        pg.evaluate(GLIDE_JS, "#dq"); pg.fill("#dq", ""); pg.type("#dq", "מהן דרישות הבדיקה של משאבה P-101?", delay=18)
        click("#docBtn", 250)   # ask at once: the answer takes a few seconds, the voice describes it meanwhile
        on("המשאבה"); spot("#docAnswer")
        on("מסמך")
        try:
            pg.wait_for_selector("#docAnswer .cite, #docAnswer .src-list", timeout=15000)
        except Exception:
            pass
        spot("#docAnswer .txt")
        on("המקור"); spot("#docAnswer .src-list")
        on("לחיצה"); click("#docAnswer .src-list button")
        on("העמוד"); spot("#docPreview")

        # 7. procurement
        scene("h07_proc", "השוואת הצעות ספק")
        go("proc")
        on("הצעות"); spot("#procCmp")
        on("נחסמת"); spot("#procCmp table")
        on("מזיז"); spot('[data-w="price"]'); pg.evaluate(SLIDE_JS, ['[data-w="price"]', 55, 1400])
        on("ההמלצה"); spot("#procRec")

        # 8. legal
        scene("h08_legal", "חוזה מול מדיניות")
        go("legal")
        on("מדיניות"); spot("#lgRules")
        on("פונה"); spot(".lg-i.inj")
        on("קוד"); spot("#lgInj")
        on("מסומנת"); spot("#lgKpis .kpi:nth-child(4)")

        # 9. governance
        scene("h09_gov", "ממשל AI ואבטחה")
        go("gov")
        on("זרימת"); spot("#govFlow")
        on("ההרשאות"); spot("#govAgents")
        on("העלות"); spot("#govCost")
        on("בלבד"); spot("#govArch")
        on("נתיב"); spot("#govArch svg rect:last-of-type")
        on("מסנן"); click('#auditSeg [data-f="guard"]')
        on("ופותח"); click("[data-aud]")
        on("ומשורשרת"); spot("#mdlB pre.json")

        # 10. portfolio
        scene("h10_portfolio", "תיק יוזמות")
        pg.evaluate("document.getElementById('mdl').hidden = true")
        go("portfolio")
        on("פותח"); click(".kb-col:first-child .kb-card[data-pf]")
        on("חושב"); spot(".prio-parts")
        on("ומעביר"); click('[data-stage="1"]')
        on("נרשם"); spot("#mdlB .ini-top")

        # 11. ROI
        scene("h11_roi", "ערך עסקי")
        pg.evaluate("document.getElementById('mdl').hidden = true")
        go("roi")
        on("בשלושה"); spot("table.sc")
        on("מזיז"); spot('[data-rs="adoption_pct"]'); pg.evaluate(SLIDE_JS, ['[data-rs="adoption_pct"]', 90, 1500])
        on("מתעדכן"); spot("#roiChart")
        on("קיבולת"); spot("#roiOut .kpi:first-child")

        # 12. 90-day plan
        scene("h12_plan", "תוכנית 90 יום")
        go("roadmap")
        on("להבין"); spot(".rm.r0")
        on("פיילוטים"); spot(".rm.r1")
        on("שער"); spot("#rmGates")
        hold()

        pg.set_content(END_SLIDE)
        pg.wait_for_timeout(300)
        scene("h13_end", "")
        hold()
        pg.wait_for_timeout(1200)
        total = now()
        video = pg.video.path()
        ctx.close(); b.close()

    (HUB / "raw_marks.json").write_text(json.dumps({"video": str(video), "marks": marks}, ensure_ascii=False), encoding="utf-8")
    compose(Path(video), marks, clips, lengths, total, missed, tmp)


def compose(video: Path, marks: list, clips: dict, lengths: dict, total: float, missed: list, tmp: Path) -> None:
    mp4 = OUT / "hub_narrated.mp4"
    seen = find_marks(video, len(marks))
    # the clock of the script and of the video differ by a constant: measure it on the marks the video shows
    deltas = sorted(seen[i] - marks[i][1] for i in seen)
    delta = deltas[len(deltas) // 2] if deltas else 0.0
    for i, (sid, t) in enumerate(marks):
        print(f"  {sid}: script {t + delta:7.2f}  video {seen.get(i, float('nan')):7.2f}")
    fixed: list = []
    for i, (sid, t) in enumerate(marks):  # the video is the truth: a mark in order, with a plausible gap to the last one
        if not fixed:
            ok = i in seen
            fixed.append((sid, seen[i] if ok else t + delta)); continue
        gap = t - marks[i - 1][1]
        ok = i in seen and 0.6 * gap <= seen[i] - fixed[-1][1] <= 2.0 * gap + 1.0
        fixed.append((sid, seen[i] if ok else fixed[-1][1] + 1.25 * gap))
    print("marks seen", len(seen), "of", len(marks), "clock offset", round(delta, 2))
    # The recorded video runs slower than the real clock (up to ~30% under load), so actions drift late inside a
    # scene. Stretch each scene back to its real duration between its marks, then lay the audio on real times.
    vm = [x for _, x in fixed]
    sm = [x + delta for _, x in marks]
    vend = dur(video)
    factors = [(sm[i + 1] - sm[i]) / max(0.1, vm[i + 1] - vm[i]) for i in range(len(vm) - 1)]
    tail_f = sorted(factors)[len(factors) // 2] if factors else 1.0
    lead = min(0.4, vm[0])
    parts = [f"[0:v]trim=start={vm[0] - lead:.3f}:end={vm[0]:.3f},setpts=PTS-STARTPTS[w0];"]
    for i in range(len(vm)):
        v0, v1 = vm[i], (vm[i + 1] if i + 1 < len(vm) else vend)
        f = factors[i] if i < len(factors) else tail_f
        parts.append(f"[0:v]trim=start={v0:.3f}:end={v1:.3f},setpts=(PTS-STARTPTS)*{f:.4f}[w{i + 1}];")
    warped = tmp / "warped.mp4"
    fcw = "".join(parts) + "".join(f"[w{k}]" for k in range(len(vm) + 1)) + f"concat=n={len(vm) + 1}:v=1:a=0,fps=25[v]"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(video), "-filter_complex", fcw, "-map", "[v]",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(warped)], check=True)
    print("scene stretch factors", [round(x, 2) for x in factors])
    video = warped
    marks = [(sid, lead + (sm[i] - sm[0])) for i, (sid, _) in enumerate(marks)]
    off = max(0.0, marks[0][1] - 0.4)
    marks = [(sid, t - off) for sid, t in marks]
    vdur = dur(video) - off
    keep, cur, shift, prev_end, shifted = [], 0.0, 0.0, None, []
    for sid, t in marks:
        if prev_end is not None and t - prev_end > MAX_GAP:
            a, b2 = prev_end + 0.25, t - 0.1
            keep.append((cur, a)); shift += b2 - a; cur = b2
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
    segs = "".join(f"[0:v]trim=start={a:.3f}:end={b2:.3f},setpts=PTS-STARTPTS[s{k}];" for k, (a, b2) in enumerate(keep))
    vlen = sum(b2 - a for a, b2 in keep)
    end = max(vlen, used[-1][1] + lengths[used[-1][0]] + 1.0)
    fc = (segs + "".join(f"[s{k}]" for k in range(len(keep))) + f"concat=n={len(keep)}:v=1:a=0[vc];"
          f"[vc]delogo=x=2:y={H - 14}:w=12:h=12,tpad=stop_mode=clone:stop_duration={end - vlen + 0.1:.2f}[vout];" + fc)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{off:.2f}", "-i", str(video), *inputs, "-filter_complex", fc,
                    "-map", "[vout]", "-map", "[aout]", "-t", f"{end:.2f}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-crf", "21", "-preset", "medium", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(mp4)], check=True)
    (HUB / "marks.json").write_text(json.dumps({"marks": marks, "total": total, "cues_missed": missed}, indent=1, ensure_ascii=False), encoding="utf-8")
    print("saved", mp4, f"{end:.0f}s", f"cut {shift:.1f}s of waiting", "cues missed:", missed or "none")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--compose":  # re-run only the ffmpeg part on the last recording
        rm = json.loads((HUB / "raw_marks.json").read_text(encoding="utf-8"))
        cl = {f.stem: f for f in (HUB / "vo").glob("*.mp3")}
        compose(Path(rm["video"]), [tuple(x) for x in rm["marks"]], cl, {k: dur(v) for k, v in cl.items()}, 0.0, [], OUT / "_raw_vo")
    else:
        sys.exit(main())
