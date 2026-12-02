"""Capture the Hub for the edited film: one sharp still per screen state, plus where every action happens.

The old walkthrough was a live screen recording, retimed to the narration. Playwright records at a
variable frame rate, so the result stuttered. Here the app is driven at its own pace and only
photographed: every state is a 2x full-page still, every target is a rectangle in page pixels, and
every action is timed to the word that names it. docs/video/hf/build.py turns that into a
HyperFrames film where the camera, the cursor and the changes are eased frame by frame.

  python docs/video/capture_hub.py          (the dashboard must be running on :8600 with PLANT_DEMO_CONTROLS=1)

Writes docs/video/hf/assets/shots/*.jpg and docs/video/hf/data/beats.json.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
HUB = ROOT / "docs" / "video" / "hub"
HF = ROOT / "docs" / "video" / "hf"
SHOTS = HF / "assets" / "shots"
BASE = "http://127.0.0.1:8600"
W, H = 1920, 1080
LEAD_IN = 0.45   # the voice starts this long after the scene does, so the cut is seen before it is heard
TAIL = 0.55

CAPTURE_CSS = """
.toasts{visibility:hidden!important}
.app{background:linear-gradient(to left, var(--panel2) 0 247px, var(--line) 247px 248px, transparent 248px)!important}
*{caret-color:transparent!important}
"""


def dur(p: Path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                         capture_output=True, text=True).stdout.strip()
    return float(out)


def _norm(s: str) -> str:
    return re.sub(r"[^\w]", "", s.replace("־", "").replace("-", "")).lower()


def api(path: str, body: dict | None = None, tok: str | None = None) -> dict:
    r = urllib.request.Request(BASE + path, data=json.dumps(body or {}).encode(), method="POST",
                               headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + tok} if tok else {})})
    return json.loads(urllib.request.urlopen(r, timeout=300).read().decode("utf-8"))


class Cap:
    def __init__(self, pg, cues: dict, texts: dict, lengths: dict):
        self.pg, self.cues, self.texts, self.lengths = pg, cues, texts, lengths
        self.scenes: list[dict] = []
        self.sc: dict | None = None
        self.pos = 0.0
        self.missed: list[str] = []
        self.modal_y: float | None = None

    # ---------- timing ----------
    def t(self, word: str) -> float:
        sid = self.sc["id"]
        for w in self.cues.get(sid, {}).get("words", []):
            if w["t"] >= self.pos - 0.01 and _norm(word) in _norm(w["w"]):
                self.pos = w["t"] + 0.01
                return round(LEAD_IN + w["t"], 3)
        txt = self.texts.get(sid, "")
        i = txt.find(word)
        self.missed.append(f"{sid}:{word}")
        est = self.lengths.get(sid, 0) * (i / max(1, len(txt))) if i >= 0 else self.pos
        self.pos = max(self.pos, est) + 0.01
        return round(LEAD_IN + self.pos, 3)

    def ev(self, **k) -> None:
        self.sc["ev"].append(k)

    # ---------- the page ----------
    def rect(self, sel: str) -> list[float] | None:
        return self.pg.evaluate("""(s) => { const e = typeof s === 'string' ? document.querySelector(s) : null;
          if (!e) return null; const r = e.getBoundingClientRect();
          if (!r.width && !r.height) return null;
          return [r.left, r.top + scrollY, r.width, r.height]; }""", sel)

    def shot(self, modal: bool = False) -> int:
        """A still of the current state. Normal states are the whole page from the top; a state with a
        dialog open is the browser window where it is (the dialog is fixed to the window)."""
        pg, sid = self.pg, self.sc["id"]
        n = len(self.sc["states"])
        name = f"{sid}_{n:02d}.jpg"
        if modal:
            y = pg.evaluate("scrollY")
            pg.screenshot(path=str(SHOTS / name), type="jpeg", quality=90)
            st = {"img": f"assets/shots/{name}", "y": y, "h": H, "modal": True}
        else:
            pg.evaluate("window.scrollTo(0, 0)")
            pg.wait_for_timeout(120)
            h = pg.evaluate("Math.max(document.documentElement.scrollHeight, innerHeight)")
            pg.screenshot(path=str(SHOTS / name), type="jpeg", quality=90, full_page=True)
            st = {"img": f"assets/shots/{name}", "y": 0, "h": h, "modal": False}
        self.sc["states"].append(st)
        return n

    def toasts(self) -> list[dict]:
        return self.pg.evaluate("""() => [...document.querySelectorAll('#toasts .toast')].map(t => ({
          title: (t.querySelector('b') || {}).textContent || '', body: t.textContent.replace((t.querySelector('b') || {}).textContent || '', ''),
          tone: t.classList.contains('green') ? 'green' : t.classList.contains('amber') ? 'amber' : ''}))""")

    def clear_toasts(self) -> None:
        self.pg.evaluate("() => { const t = document.getElementById('toasts'); if (t) t.innerHTML = ''; }")

    # ---------- the film's verbs ----------
    def scene(self, sid: str, caption: str, enter: str = "swap", modal_first: bool = False) -> None:
        self.sc = {"id": sid, "caption": caption, "enter": enter, "states": [], "ev": [],
                   "vo": f"assets/vo/{sid}.mp3", "vo_len": self.lengths.get(sid, 0.0),
                   "dur": round(LEAD_IN + self.lengths.get(sid, 0.0) + TAIL, 3)}
        self.scenes.append(self.sc)
        self.pos = 0.0
        self.shot(modal=modal_first)

    def go(self, view: str, wait: int = 3500) -> None:
        self.pg.evaluate(f"location.hash = '#/{view}'")
        self.pg.wait_for_timeout(wait)

    def spot(self, word: str, sel: str, cursor: bool = True, zoom: float | None = None) -> None:
        t, r = self.t(word), self.rect(sel)
        if not r:
            self.missed.append(f"{self.sc['id']}:rect {sel}")
            return
        self.ev(k="cam", t=t, r=r, **({"zoom": zoom} if zoom else {}))
        if cursor:
            self.ev(k="cur", t=t, x=r[0] + r[2] * 0.55, y=r[1] + min(r[3] * 0.5, 60))

    def click(self, word: str, sel: str, wait: int = 1200, modal: bool = False, cam: bool = True, ready: str | None = None) -> None:
        """Click as a person would: the camera shows the target, the cursor lands, presses, the screen changes."""
        pg = self.pg
        t = self.t(word)
        if modal:  # the dialog opens over the window: the element must be in the window, and the camera shows the window
            pg.evaluate("(s) => document.querySelector(s).scrollIntoView({block: 'center'})", sel)
            pg.wait_for_timeout(250)
        r = self.rect(sel)
        if not r:
            self.missed.append(f"{self.sc['id']}:click {sel}")
            return
        if modal:
            y = pg.evaluate("scrollY")
            self.ev(k="cam", t=t, r=[0, y, W, H], exact=True)
        elif cam:
            self.ev(k="cam", t=t, r=r)
        self.ev(k="cur", t=round(t - 0.12, 3), x=r[0] + r[2] / 2, y=r[1] + r[3] / 2)
        self.ev(k="click", t=t)
        self.clear_toasts()
        pg.evaluate("(s) => { const e = document.querySelector(s); if (e) e.click(); }", sel)
        if ready:
            try:
                pg.wait_for_selector(ready, timeout=60000)
            except Exception:
                self.missed.append(f"{self.sc['id']}:ready {ready}")
        pg.wait_for_timeout(wait)
        n = self.shot(modal=modal)
        self.ev(k="state", t=round(t + 0.1, 3), i=n)
        for k, ts in enumerate(self.toasts()[:1]):
            self.ev(k="toast", t=round(t + 0.35, 3), **ts)

    def type(self, word: str, sel: str, text: str) -> None:
        t, r = self.t(word), self.rect(sel)
        st = self.pg.evaluate("""(s) => { const c = getComputedStyle(document.querySelector(s));
          return {bg: c.backgroundColor, fg: c.color, fs: c.fontSize, fw: c.fontWeight, pad: c.paddingInlineStart, rad: c.borderRadius,
                  pw: document.querySelector(s).type === 'password'}; }""", sel)
        self.ev(k="cam", t=t, r=r)
        self.ev(k="cur", t=round(t - 0.15, 3), x=r[0] + r[2] * 0.85, y=r[1] + r[3] / 2)
        self.ev(k="click", t=t)
        self.ev(k="type", t=round(t + 0.2, 3), r=r, text=text, d=round(min(2.2, 0.045 * len(text)), 2), style=st)
        self.pg.fill(sel, text)

    def drag(self, word: str, sel: str, to: float, steps: int = 4) -> None:
        """Drag a slider: the cursor carries the thumb, the screen follows in steps."""
        pg = self.pg
        t = self.t(word)
        info = pg.evaluate("""(s) => { const e = document.querySelector(s); const r = e.getBoundingClientRect();
          return {x: r.left, y: r.top + scrollY, w: r.width, h: r.height, v: +e.value, min: +e.min || 0, max: +e.max || 100,
                  rtl: getComputedStyle(e).direction === 'rtl'}; }""", sel)

        def tx(v: float) -> float:
            f = (v - info["min"]) / max(1e-9, info["max"] - info["min"])
            return info["x"] + (1 - f if info["rtl"] else f) * info["w"]

        cy = info["y"] + info["h"] / 2
        self.ev(k="cam", t=t, r=[info["x"] - 40, info["y"] - 160, info["w"] + 80, info["h"] + 320])
        self.ev(k="cur", t=round(t - 0.1, 3), x=tx(info["v"]), y=cy)
        self.ev(k="click", t=t, hold=True)
        for k in range(1, steps + 1):
            v = info["v"] + (to - info["v"]) * k / steps
            pg.evaluate("""([s, v]) => { const e = document.querySelector(s); e.value = v;
              e.dispatchEvent(new Event('input', {bubbles: true})); e.dispatchEvent(new Event('change', {bubbles: true})); }""", [sel, v])
            pg.wait_for_timeout(900)
            n = self.shot()
            tk = round(t + 0.32 * k, 3)
            self.ev(k="cur", t=tk, x=tx(v), y=cy, ease="none")
            self.ev(k="state", t=tk, i=n, quick=True)
        self.ev(k="release", t=round(t + 0.32 * steps + 0.05, 3))

    def series(self, t0: float, t1: float, every: int, until: str, max_n: int = 12) -> None:
        """A process that runs by itself (a simulated day): stills while it runs, spread from t0 to t1."""
        pg, idx = self.pg, []
        for _ in range(max_n):
            pg.wait_for_timeout(every)
            idx.append(self.shot())
            if pg.evaluate(until):
                break
        for k, n in enumerate(idx):
            self.ev(k="state", t=round(t0 + (t1 - t0) * (k + 1) / (len(idx) + 1), 3), i=n)


def main() -> None:
    if SHOTS.exists():
        shutil.rmtree(SHOTS)
    SHOTS.mkdir(parents=True)
    (HF / "data").mkdir(parents=True, exist_ok=True)
    clips = {f.stem: f for f in (HUB / "vo").glob("*.mp3")}
    lengths = {k: round(dur(v), 3) for k, v in clips.items()}
    cues = json.loads((HUB / "cues_aligned.json").read_text(encoding="utf-8"))
    texts = {s["id"]: s["text"] for s in json.loads((HUB / "narration.json").read_text(encoding="utf-8"))["segments"]}

    # a clean, known state: no decisions taken, a simulated day ahead of us
    tok = api("/api/login", {"user": "yossi", "pin": "3333"})["token"]  # the reset needs an engineer
    api("/api/demo/reset", {}, tok)
    # warm the cached document answer so the capture does not wait on the model
    try:
        r = urllib.request.Request(BASE + "/api/docs/ask", data=json.dumps({"question": "מהן דרישות הבדיקה של משאבה P-101?"}).encode(),
                                   method="POST", headers={"Content-Type": "application/json", "Authorization": "Bearer " + api("/api/login", {"user": "yossi", "pin": "3333"})["token"]})
        urllib.request.urlopen(r, timeout=180).read()
    except Exception as e:  # noqa: BLE001
        print("warm failed:", e)

    with sync_playwright() as p:
        b = p.chromium.launch(args=["--ignore-gpu-blocklist", "--enable-gpu", "--use-angle=d3d11", "--enable-gpu-rasterization"])
        pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=2, locale="he-IL")
        pg.on("dialog", lambda d: d.dismiss())
        pg.goto(BASE)
        pg.wait_for_selector("#gate:not([hidden])", timeout=60000)
        pg.add_style_tag(content=CAPTURE_CSS)
        pg.wait_for_timeout(800)
        c = Cap(pg, cues, texts, lengths)

        # 0. what it is, then sign in as an engineer
        c.scene("h00_intro", "AI Intelligence Hub", enter="open", modal_first=True)
        c.spot("מרכז", ".gate-card", cursor=False)
        c.spot("מלאכותית", "#gateUser")
        pg.select_option("#gateUser", "yossi")
        c.type("מחליט", "#gatePin", "3333")
        c.click("נכנס", "#gateForm button[type=submit]", wait=3500, cam=False, ready="#execKpis .kpi")
        pg.add_style_tag(content=CAPTURE_CSS)

        # 1. executive picture
        c.scene("h01_exec", "תמונה ניהולית", enter="none")
        c.spot("ערך", "#execKpis .kpi:nth-child(1)")
        c.spot("החלטות", "#execKpis .kpi:nth-child(3)")
        c.spot("עלה", "#execKpis .kpi:nth-child(5)")
        c.spot("מחושב", "#execKpis .kpi:nth-child(1) .kn")
        c.spot("ובתובנות", "#execInsights")
        c.click("במשאבה", "#execInsights li.alert a", wait=3500)

        # 2. condition monitoring of the pump
        c.scene("h02_maint", "ניטור משאבה P-101", enter="none")
        c.spot("אותות", "#pumpCharts")
        c.spot("רעידות", "#pumpStrip")
        c.spot("בקוד", "#pumpAlert")
        c.spot("בדיקה", "#pumpChk")

        # 3. digital twin
        c.go("twin", 7000)
        c.scene("h03_twin", "תאום דיגיטלי")
        c.spot("מסומנת", '#hotspots [data-eq="pumpA"]')
        c.click("לחיצה", '#hotspots [data-eq="pumpA"]', wait=1500)
        c.spot("החיים", "#eqPanel")

        # 4. agents act on plant time
        c.go("agents")
        c.scene("h04_agents", "סוכנים לפי שעון המתקן")
        t_run = c.t("מריץ")
        c.pos = 0.0
        c.click("מריץ", "#advBtn", wait=600)
        t_end = c.t("בציר")
        c.pos = max(0.0, t_run - LEAD_IN + 0.02)
        c.spot("ההזמנות", '[data-agc="wo_drafter"]')
        c.spot("המבקר", '[data-agc="wo_critic"]')
        c.series(t_run + 0.6, t_end - 0.3, 2200, "!document.getElementById('advBtn').disabled")
        for _ in range(60):
            if pg.evaluate("!document.getElementById('advBtn').disabled"):
                break
            pg.wait_for_timeout(500)
        pg.wait_for_timeout(1500)
        pg.evaluate("""() => { const li = [...document.querySelectorAll('#agRuns li')].find(l => /טיוטת הזמנה/.test(l.textContent));
          if (li) li.id = '__drun'; }""")
        c.click("בציר", "#__drun", wait=1200)
        c.spot("כלים", "#agTimeline li:nth-child(3)")
        c.spot("מודל", "#agTimeline li:nth-child(5)")
        c.spot("נבדק", "#agTimeline li:nth-child(6)")

        # 5. a person approves
        c.go("approvals")
        c.scene("h05_approve", "אדם מאשר")
        c.spot("הראיות", ".ap .ap-grid")
        c.spot("המבקר", ".ap .checks")
        c.spot("שלא", ".ap .ap-steps")
        c.click("מאשר", '.ap [data-v="approve"]', wait=2000)
        c.spot("ביומן", "#apHist")

        # 5b. the decision center
        c.go("decisions")
        c.scene("h05b_decisions", "מרכז קבלת החלטות")
        c.spot("אוסף", "#dcList")
        c.click("השאלה", '#dcList li[data-dc="pump_A"]', wait=700)
        for w in ("האפשרויות", "המספרים", "הסיכונים", "ההמלצה", "וההחלטה"):
            c.click(w, "#dcNext", wait=600, cam=False)
        c.spot("בוחר", "#dcBody")
        c.click("נרשמת", "#dcDo", wait=2500)
        c.spot("השם", "#dcDone")

        # 5c. automations and the bottleneck
        c.go("auto")
        c.scene("h05c_auto", "אוטומציות וצוואר בקבוק")
        c.spot("מפת", "#auFlow")
        c.spot("צוואר", "#auAlert")
        c.spot("חמישים", "#auKpis .kpi:nth-child(2)")
        c.click("לחיצה", "#auAlert [data-propose]", wait=2000)
        c.spot("הראיות", "#auRank")
        c.spot("אישור", "#auToBe")

        # 6. documents with a source
        c.go("eng", 5000)
        c.scene("h06_docs", "שאלה על המסמכים")
        c.type("שאלה", "#dq", "מהן דרישות הבדיקה של משאבה P-101?")
        c.click("המשאבה", "#docBtn", wait=2500, ready="#docAnswer .txt, #docAnswer .nf")
        c.spot("מסמך", "#docAnswer .txt")
        c.spot("נבדק", "#docAnswer .src-list")
        c.click("לחיצה", "#docAnswer .src-list button", wait=2500)
        c.spot("העמוד", "#docPreview")

        # 7. procurement
        c.go("proc")
        c.scene("h07_proc", "השוואת הצעות ספק")
        c.spot("הצעות", "#procCmp")
        c.spot("נחסמת", "#procCmp table")
        c.drag("מזיז", '[data-w="price"]', 55)
        c.spot("ההמלצה", "#procRec")

        # 8. legal
        c.go("legal")
        c.scene("h08_legal", "חוזה מול מדיניות")
        c.spot("מדיניות", "#lgRules")
        c.spot("פונה", ".lg-i.inj")
        c.spot("קוד", "#lgInj")
        c.spot("מסומנת", "#lgKpis .kpi:nth-child(4)")

        # 9. governance
        c.go("gov", 5000)
        c.scene("h09_gov", "ממשל AI ואבטחה")
        c.spot("זרימת", "#govFlow")
        c.spot("ההרשאות", "#govAgents")
        c.spot("העלות", "#govCost")
        c.spot("בלבד", "#govArch")
        c.spot("נתיב", "#govArch svg rect:last-of-type")
        c.click("מסנן", '#auditSeg [data-f="guard"]', wait=1200)
        c.click("ופותח", "[data-aud]", wait=1200, modal=True)
        c.spot("ומשורשרת", "#mdlB pre.json")
        pg.evaluate("document.getElementById('mdl').hidden = true")

        # 9b. security and company data
        c.go("datasec")
        c.scene("h09b_datasec", "אבטחת מידע ומאגרי מידע")
        c.spot("מאגר", "#dsTbl")
        c.spot("בעלים", "#dsTbl tbody tr:nth-child(1)")
        c.click("מחובר", '[data-ds="live"]', wait=700)
        c.click("מדומה", '[data-ds="demo"]', wait=700, cam=False)
        c.click("לא", '[data-ds="planned"]', wait=700, cam=False)
        c.spot("הבקרות", "#dsChecks")
        c.spot("עצמה", "#dsChecks li:nth-child(1)")

        # 10. portfolio
        c.go("portfolio")
        c.scene("h10_portfolio", "תיק יוזמות")
        c.click("פותח", ".kb-col:first-child .kb-card[data-pf]", wait=1500, modal=True)
        c.spot("חושב", ".prio-parts")
        c.click("ומעביר", '[data-stage="1"]', wait=1500, modal=True)
        c.spot("נרשם", "#mdlB .ini-top")
        pg.evaluate("document.getElementById('mdl').hidden = true")

        # 11. business value
        c.go("roi")
        c.scene("h11_roi", "ערך עסקי")
        c.spot("בשלושה", "table.sc")
        c.drag("מזיז", '[data-rs="adoption_pct"]', 90)
        c.spot("מתעדכן", "#roiChart")
        c.spot("קיבולת", "#roiOut .kpi:first-child")

        # 11b. their own data: a historian export through the same code
        c.go("byod")
        c.scene("h11b_byod", "הנתונים שלך")
        c.spot("הנתונים", ".by-note")
        c.click("מעלים", "#bySampleMessy", wait=1500, ready="#byStep2:not([hidden]) #byMap table")
        c.spot("עמודות", "#byMap")
        c.click("קוד", "#byRun", wait=3000, ready="#byStep3:not([hidden]) #byKpis .kpi")
        c.spot("מודל", "#byKpis")
        c.spot("אפשר", "#byNot")
        c.spot("הסיבה", "#byNot")

        # 12. the first 90 days
        c.go("roadmap")
        c.scene("h12_plan", "תוכנית 90 יום")
        c.spot("להבין", ".rm.r0")
        c.spot("פיילוטים", ".rm.r1")
        c.spot("שער", "#rmGates")

        # 13. the end card is drawn in the film itself
        c.sc = None
        b.close()

    end = {"id": "h13_end", "caption": "", "enter": "dip", "states": [], "ev": [], "vo": "assets/vo/h13_end.mp3",
           "vo_len": lengths["h13_end"], "dur": round(LEAD_IN + lengths["h13_end"] + 2.2, 3),
           "words": cues.get("h13_end", {}).get("words", [])}
    c.scenes.append(end)
    data = {"lead_in": LEAD_IN, "w": W, "h": H, "scenes": c.scenes, "missed": c.missed,
            "cues": {s["id"]: cues.get(s["id"], {}).get("words", []) for s in c.scenes}}
    (HF / "data" / "beats.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    for s in c.scenes:
        (HF / "assets" / "vo").mkdir(parents=True, exist_ok=True)
        shutil.copy(clips[s["id"]], HF / "assets" / "vo" / f"{s['id']}.mp3")
    print(f"scenes {len(c.scenes)}, states {sum(len(s['states']) for s in c.scenes)}, "
          f"total {sum(s['dur'] for s in c.scenes):.1f}s, missed {c.missed}")


if __name__ == "__main__":
    main()
