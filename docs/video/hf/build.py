"""Write the HyperFrames film from the captured states (data/beats.json).

  python docs/video/capture_hub.py      (stills + where each action happens)
  python docs/video/hf/build.py         (this: index.html + compositions/*.html)
  cd docs/video/hf && npx hyperframes check && npx hyperframes render

Every move is a tween on a paused timeline, so each frame is computed, not recorded:
  - the camera is one wrapper per scene (scale + x/y, eased both ways), framing the rectangle the
    voice is talking about;
  - the cursor lives in the page and is counter-scaled, so it stays the same size when the camera
    zooms; it presses on the word that names the click;
  - a click changes the screen by cross-dissolving to the still taken after it;
  - captions are the script's words on the narration's timings, lit word by word.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

HF = Path(__file__).resolve().parent
DATA = json.loads((HF / "data" / "beats.json").read_text(encoding="utf-8"))
CUES = json.loads((HF.parent / "hub" / "cues_aligned.json").read_text(encoding="utf-8"))
W, H = 1920, 1080
LEAD_IN = DATA["lead_in"]
MAX_ZOOM = 1.6
PAD = 70

FONT = """
@font-face{font-family:"Heebo";src:url("assets/fonts/heebo-hebrew.woff2") format("woff2");font-weight:100 900;
  unicode-range:U+0307-0308,U+0590-05FF,U+200C-2010,U+20AA,U+25CC,U+FB1D-FB4F}
@font-face{font-family:"Heebo";src:url("assets/fonts/heebo-latin.woff2") format("woff2");font-weight:100 900;
  unicode-range:U+0000-00FF,U+0131,U+0152-0153,U+02BB-02BC,U+02C6,U+02DA,U+02DC,U+2000-206F,U+20AC,U+2122,U+2191,U+2193,U+2212,U+2215,U+FEFF,U+FFFD}
"""
INK, MUTED, CYAN, GROUND = "#eef6fb", "rgba(226,238,246,.42)", "#22c3e6", "#060f19"

CURSOR_SVG = ('<svg viewBox="0 0 28 32" width="28" height="32"><path d="M2 2 L2 25 L8.2 19.4 L12.4 29 L16.6 27.2 L12.5 17.8 L20.8 17.6 Z" '
              'fill="#ffffff" stroke="#0a1622" stroke-width="1.8" stroke-linejoin="round"/></svg>')


def r3(x: float) -> float:
    return round(x, 3)


def esc(s: str) -> str:
    return html.escape(s, quote=True)


# ---------------------------------------------------------------- camera framing
def frame(r, ph, modal_y=None, exact=False, zoom=None):
    x, y, w, h = r
    if exact:
        s, X, Y = 1.0, 0.0, y
    else:
        s = min(W / (w + 2 * PAD), H / (h + 2 * PAD), zoom or MAX_ZOOM)
        s = max(1.0, s)
        vw, vh = W / s, H / s
        X = x + w / 2 - vw / 2
        Y = y + h / 2 - vh / 2 if h + 2 * PAD <= vh else y - PAD
    vw, vh = W / s, H / s
    if modal_y is not None:
        lo, hi = modal_y, modal_y + H - vh
    else:
        lo, hi = 0.0, max(0.0, ph - vh)
    X = min(max(X, 0.0), W - vw)
    Y = min(max(Y, lo), hi)
    return (r3(s), r3(X), r3(Y))


# ---------------------------------------------------------------- one scene
def scene_html(sc: dict, idx: int, nxt: dict | None) -> str:
    sid, dur = sc["id"], sc["dur"]
    states = sc["states"]
    ev = sorted(sc["ev"], key=lambda e: e["t"])
    world_h = max(s["y"] + s["h"] for s in states)
    tl: list[str] = []
    P = f"#{sid}-"

    # which state shows at time t
    shows = [(0.0, 0)] + [(e["t"], e["i"]) for e in ev if e["k"] == "state"]

    def state_at(t: float) -> dict:
        cur = 0
        for ts, i in shows:
            if ts <= t + 1e-6:
                cur = i
        return states[cur]

    # navigation by click into the next scene: end on the page top, as the next scene begins
    if nxt and nxt.get("enter") == "none":
        clicks = [e for e in ev if e["k"] == "click"]
        if clicks:
            ev.append({"k": "cam", "t": r3(clicks[-1]["t"] + 0.75), "r": [0, 0, W, H], "exact": True, "reset": True})
            ev.sort(key=lambda e: e["t"])

    # ---- camera
    cam = (1.0, 0.0, 0.0)
    cam_end = 0.0
    init = ""
    first = next((e for e in ev if e["k"] == "cam"), None)
    if sc.get("enter") == "open" and first:  # the film opens already framed on its subject
        st0 = state_at(first["t"])
        cam = frame(first["r"], st0["h"] + st0["y"], st0["y"] if st0["modal"] else None, first.get("exact", False), first.get("zoom"))
        init = f'tl.set("{P}world",{{x:{r3(-cam[1] * cam[0])},y:{r3(-cam[2] * cam[0])},scale:{cam[0]}}},0);tl.set("{P}cur",{{scale:{r3(1 / cam[0])}}},0);'
    for e in ev:
        if e["k"] != "cam":
            continue
        st = state_at(e["t"])
        tgt = (1.0, 0.0, 0.0) if e.get("reset") else frame(e["r"], st["h"] + st["y"], st["y"] if st["modal"] else None,
                                                            e.get("exact", False), e.get("zoom"))
        if abs(tgt[0] - cam[0]) < 0.04 and abs(tgt[1] - cam[1]) < 50 and abs(tgt[2] - cam[2]) < 50:
            continue
        start = max(cam_end, e["t"] - 0.55)
        d = max(0.42, e["t"] + 0.35 - start)
        s, X, Y = tgt
        tl.append(f'tl.to("{P}world",{{x:{r3(-X * s)},y:{r3(-Y * s)},scale:{s},duration:{r3(d)},ease:"power2.inOut"}},{r3(start)});')
        tl.append(f'tl.to("{P}cur",{{scale:{r3(1 / s)},duration:{r3(d)},ease:"power2.inOut"}},{r3(start)});')
        cam, cam_end = tgt, start + d

    # ---- cursor
    curs = [e for e in ev if e["k"] == "cur"]
    cur_end = 0.0
    if curs:
        f0 = curs[0]
        sx, sy = f0["x"] + 260, f0["y"] + 190
        tl.append(f'tl.set("{P}cur",{{x:{r3(sx)},y:{r3(sy)}}},0);')
        tl.append(f'tl.fromTo("{P}cur",{{opacity:0}},{{opacity:1,duration:0.25,ease:"power1.out"}},{r3(max(0, f0["t"] - 0.9))});')
        for e in curs:
            start = max(cur_end, e["t"] - 0.65)
            d = max(0.22, e["t"] - start)
            ease = e.get("ease", "power2.inOut")
            tl.append(f'tl.to("{P}cur",{{x:{r3(e["x"])},y:{r3(e["y"])},duration:{r3(d)},ease:"{ease}"}},{r3(start)});')
            cur_end = start + d
    for e in ev:
        if e["k"] == "click":
            tl.append(f'tl.to("{P}curi",{{scale:0.78,duration:0.07,ease:"power2.out"}},{r3(e["t"] - 0.05)});')
            if not e.get("hold"):
                tl.append(f'tl.to("{P}curi",{{scale:1,duration:0.16,ease:"power2.out"}},{r3(e["t"] + 0.04)});')
        if e["k"] == "release":
            tl.append(f'tl.to("{P}curi",{{scale:1,duration:0.16,ease:"power2.out"}},{r3(e["t"])});')

    # ---- states
    prev = 0
    for e in ev:
        if e["k"] != "state":
            continue
        d = 0.12 if e.get("quick") else 0.24
        tl.append(f'tl.fromTo("{P}s{e["i"]}",{{opacity:0}},{{opacity:1,duration:{d},ease:"power1.out"}},{r3(e["t"])});')
        tl.append(f'tl.set("{P}s{prev}",{{opacity:0}},{r3(e["t"] + d + 0.02)});')
        prev = e["i"]

    # ---- typing
    typed_html = []
    for k, e in enumerate([e for e in ev if e["k"] == "type"]):
        x, y, w, h = e["r"]
        stl = e.get("style", {})
        chars = ["•"] * len(e["text"]) if stl.get("pw") else list(e["text"])
        spans = "".join(f'<span class="ch">{esc(c) if c != " " else "&nbsp;"}</span>' for c in chars)
        typed_html.append(
            f'<div id="{sid}-ty{k}" class="typed" style="left:{x + 1.5}px;top:{y + 1.5}px;width:{w - 3}px;height:{h - 3}px;'
            f'line-height:{h - 3}px;background:{stl.get("bg", "#0d1b29")};color:{stl.get("fg", INK)};font-size:{stl.get("fs", "16px")};'
            f'font-weight:{stl.get("fw", "400")};padding-inline-start:{stl.get("pad", "12px")};border-radius:{stl.get("rad", "8px")}">{spans}</div>')
        n = max(1, len(chars))
        tl.append(f'tl.fromTo("#{sid}-ty{k}",{{opacity:0}},{{opacity:1,duration:0.08}},{r3(e["t"] - 0.05)});')
        tl.append(f'tl.fromTo("#{sid}-ty{k} .ch",{{opacity:0}},{{opacity:1,duration:0.01,stagger:{r3(e["d"] / n)}}},{r3(e["t"])});')
        nxt_state = next((s["t"] for s in ev if s["k"] == "state" and s["t"] > e["t"]), None)
        if nxt_state is not None:
            tl.append(f'tl.set("#{sid}-ty{k}",{{opacity:0}},{r3(nxt_state + 0.26)});')

    # ---- toasts (screen space)
    toast_html = []
    for k, e in enumerate([e for e in ev if e["k"] == "toast"]):
        tone = {"green": "#2fd17a", "amber": "#f5a524"}.get(e.get("tone"), CYAN)
        toast_html.append(f'<div id="{sid}-to{k}" class="toast" style="border-inline-start-color:{tone}"><b>{esc(e["title"])}</b><span>{esc(e["body"].strip())}</span></div>')
        t0 = e["t"]
        t1 = min(dur - 0.3, t0 + 3.6)
        tl.append(f'tl.fromTo("#{sid}-to{k}",{{opacity:0,y:26}},{{opacity:1,y:0,duration:0.5,ease:"expo.out"}},{r3(t0)});')
        tl.append(f'tl.to("#{sid}-to{k}",{{opacity:0,y:10,duration:0.22,ease:"power2.in"}},{r3(t1)});')

    # ---- chapter chip
    words = sc["caption"].split()
    words = words if sc.get("enter") != "open" else []  # the opening shot carries its own title
    chip = f'<div id="{sid}-chip" class="chip"><i>{idx:02d}</i><span class="cw">{esc(sc["caption"])}</span></div>' if words else ""
    if chip:
        tl.append(f'tl.fromTo("#{sid}-chip",{{opacity:0}},{{opacity:1,duration:0.15}},0.35);')
        tl.append(f'tl.fromTo("#{sid}-chip .cw",{{opacity:0,filter:"blur(6px)"}},{{opacity:1,filter:"blur(0px)",duration:0.2,ease:"power2.out"}},0.38);')
        tl.append(f'tl.to("#{sid}-chip",{{opacity:0,filter:"blur(6px)",duration:0.22,ease:"power2.in"}},{r3(min(dur - 0.4, 4.2))});')

    # ---- enter and leave
    enter = sc.get("enter", "swap")
    if enter == "swap":
        tl.append(f'tl.fromTo("{P}stage",{{opacity:0,filter:"blur(8px)"}},{{opacity:1,filter:"blur(0px)",duration:0.24,ease:"power2.out"}},0);')
        tl.append(f'tl.fromTo("{P}stage",{{scale:1.035}},{{scale:1,duration:0.75,ease:"expo.out"}},0);')
    elif enter == "open":
        tl.append(f'tl.fromTo("{P}stage",{{scale:1.06}},{{scale:1,duration:2.4,ease:"power3.out"}},0);')
    if nxt and nxt.get("enter") in ("swap", "dip"):
        tl.append(f'tl.to("{P}stage",{{opacity:0,filter:"blur(8px)",duration:0.18,ease:"power2.in"}},{r3(dur - 0.2)});')

    imgs = "\n      ".join(
        f'<img id="{sid}-s{i}" class="st" src="{s["img"]}" style="top:{s["y"]}px;height:{s["h"]}px;opacity:{1 if i == 0 else 0}" alt="">'
        for i, s in enumerate(states))
    return f"""<template>
  <style>
    {FONT}
    #root{{position:absolute;inset:0;overflow:hidden;background:{GROUND};font-family:"Heebo",sans-serif}}
    #{sid}-stage{{position:absolute;inset:0;transform-origin:50% 50%}}
    #{sid}-world{{position:absolute;left:0;top:0;width:{W}px;height:{world_h}px;transform-origin:0 0}}
    #root .st{{position:absolute;left:0;width:{W}px;display:block}}
    #root .typed{{position:absolute;direction:rtl;white-space:nowrap;overflow:hidden;opacity:0;font-family:"Heebo",sans-serif;box-sizing:border-box}}
    #{sid}-cur{{position:absolute;left:0;top:0;width:28px;height:32px;opacity:0;transform-origin:0 0;filter:drop-shadow(0 3px 6px rgba(0,0,0,.45))}}
    #{sid}-curi{{width:28px;height:32px;transform-origin:4px 4px}}
    #root .toast{{position:absolute;right:56px;bottom:150px;min-width:460px;max-width:760px;direction:rtl;background:rgba(10,22,34,.96);
      border:1px solid rgba(80,190,230,.35);border-inline-start:4px solid {CYAN};border-radius:12px;padding:16px 22px;color:{INK};
      box-shadow:0 18px 50px rgba(0,0,0,.5);opacity:0;display:flex;flex-direction:column;gap:5px}}
    #root .toast b{{font-size:30px;font-weight:700}}
    #root .toast span{{font-size:28px;color:rgba(226,238,246,.78);line-height:1.35}}
    #root .chip{{position:absolute;right:56px;top:40px;direction:rtl;display:flex;gap:10px;align-items:center;background:rgba(6,15,25,.86);
      border:1px solid rgba(34,195,230,.45);border-radius:999px;padding:10px 22px 10px 24px;color:{INK};font-size:30px;font-weight:600;opacity:0}}
    #root .chip i{{font-style:normal;color:{CYAN};font-weight:700;font-variant-numeric:tabular-nums;margin-inline-end:4px}}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="{W}" data-height="{H}">
    <div id="{sid}-stage">
      <div id="{sid}-world">
      {imgs}
      {"".join(typed_html)}
        <div id="{sid}-cur"><div id="{sid}-curi">{CURSOR_SVG}</div></div>
      </div>
    </div>
    {"".join(toast_html)}
    {chip}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.set("{P}world", {{x: 0, y: 0, scale: 1}}, 0);
    {init}
    {chr(10).join("    " + x for x in tl)}
    tl.set({{}}, {{}}, {r3(dur)});
    window.__timelines["{sid}"] = tl;
  </script>
</template>
"""


# ---------------------------------------------------------------- the end card
def end_html(sc: dict) -> str:
    sid, dur = sc["id"], sc["dur"]
    words = CUES.get(sid, {}).get("words", [])

    def at(w: str, dflt: float) -> float:
        for x in words:
            if w in x["w"]:
                return r3(LEAD_IN + x["t"])
        return dflt

    t1, t2, t3 = at("מספר", 0.6), at("פעולה", 2.5), at("נבדק", 5.0)
    lines = [("e1", "כל מספר מחושב", t1), ("e2", "כל פעולה עוברת אדם", t2), ("e3", "182 בדיקות אוטומטיות · eval של 25 תרחישים", t3)]
    tl = [f'tl.fromTo("#{sid}-bg",{{opacity:0}},{{opacity:1,duration:0.5,ease:"power2.out"}},0);',
          f'tl.fromTo("#{sid}-brand",{{opacity:0,filter:"blur(8px)"}},{{opacity:1,filter:"blur(0px)",duration:0.2,ease:"power2.out"}},0.25);']
    for i, (k, _, t) in enumerate(lines):
        tl.append(f'tl.fromTo("#{sid}-{k} .w",{{opacity:0,filter:"blur(6px)"}},{{opacity:1,filter:"blur(0px)",duration:0.14,stagger:0.07,ease:"power2.out"}},{t});')
        if i:
            tl.append(f'tl.to("#{sid}-{lines[i - 1][0]}",{{color:"rgba(226,238,246,.5)",duration:0.3}},{t});')
    # the last hold: all three lines at full strength
    tl.append(f'tl.to("#{sid}-e1, #{sid}-e2",{{color:"{INK}",duration:0.5,ease:"power2.out"}},{r3(t3 + 2.6)});')
    tl.append(f'tl.fromTo("#{sid}-foot",{{opacity:0}},{{opacity:1,duration:0.4}},{r3(t3 + 2.0)});')
    rows = "".join(f'<div id="{sid}-{k}" class="ln">' + "".join(f'<span class="w">{esc(w)}</span> ' for w in txt.split()) + "</div>" for k, txt, _ in lines)
    return f"""<template>
  <style>
    {FONT}
    #root{{position:absolute;inset:0;overflow:hidden;background:{GROUND};font-family:"Heebo",sans-serif;direction:rtl}}
    #{sid}-bg{{position:absolute;inset:0;background:radial-gradient(1200px 700px at 70% 30%, rgba(34,195,230,.10), transparent 60%), {GROUND}}}
    #{sid}-brand{{position:absolute;right:190px;top:190px;color:{CYAN};font-size:34px;font-weight:600;letter-spacing:.01em}}
    #{sid}-lines{{position:absolute;right:190px;top:300px;display:flex;flex-direction:column;gap:22px}}
    #root .ln{{color:{INK};font-size:84px;font-weight:700;line-height:1.08}}
    #root .ln .w{{display:inline-block}}
    #{sid}-e3{{font-size:52px;font-weight:600;margin-top:18px}}
    #{sid}-foot{{position:absolute;right:190px;bottom:150px;color:rgba(226,238,246,.6);font-size:28px}}
  </style>
  <div id="root" data-composition-id="{sid}" data-width="{W}" data-height="{H}">
    <div id="{sid}-bg"></div>
    <div id="{sid}-brand">AI Intelligence Hub</div>
    <div id="{sid}-lines">{rows}</div>
    <div id="{sid}-foot">איליה נודלמן · הדגמה עצמאית על מתקן התפלה מדומה ונתונים סינתטיים</div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join("    " + x for x in tl)}
    tl.set({{}}, {{}}, {r3(dur)});
    window.__timelines["{sid}"] = tl;
  </script>
</template>
"""


# ---------------------------------------------------------------- captions
def groups(words: list[dict]) -> list[list[dict]]:
    out, cur = [], []
    for i, w in enumerate(words):
        if cur and (w["t"] - cur[-1]["e"] > 0.45 or len(cur) >= 7 or sum(len(x["w"]) + 1 for x in cur) + len(w["w"]) > 44):
            out.append(cur)
            cur = []
        cur.append(w)
        if re.search(r"[.,:?!]$", w["w"]) and len(cur) >= 3:
            out.append(cur)
            cur = []
    if cur:
        out.append(cur)
    return out


def captions_html(starts: dict, total: float, scenes: list) -> str:
    items, tl = [], []
    k = 0
    for sc in scenes:
        sid = sc["id"]
        if sid == "h13_end":
            continue
        base = starts[sid] + LEAD_IN
        gs = groups(CUES.get(sid, {}).get("words", []))
        for gi, g in enumerate(gs):
            t0 = base + g[0]["t"] - 0.08
            nxt = base + gs[gi + 1][0]["t"] - 0.08 if gi + 1 < len(gs) else base + g[-1]["e"] + 0.6
            t1 = min(base + g[-1]["e"] + 0.35, nxt - 0.02)
            words = "".join(f'<span class="w" id="cw{k}-{j}">{esc(w["w"])}</span> ' for j, w in enumerate(g))
            items.append(f'<div id="cg{k}" class="clip cg" data-start="{r3(t0)}" data-duration="{r3(t1 - t0)}" data-track-index="1"><div class="in">{words}</div></div>')
            tl.append(f'tl.fromTo("#cg{k} .in",{{opacity:0}},{{opacity:1,duration:0.1}},{r3(t0)});')
            for j, w in enumerate(g):
                tl.append(f'tl.to("#cw{k}-{j}",{{color:"{INK}",duration:0.12}},{r3(base + w["t"])});')
            k += 1
    return f"""<template>
  <style>
    {FONT}
    #root{{position:absolute;inset:0;pointer-events:none;font-family:"Heebo",sans-serif}}
    #root .cg{{position:absolute;left:0;right:0;bottom:44px;display:flex;justify-content:center}}
    #root .in{{direction:rtl;max-width:1500px;text-align:center;background:rgba(4,10,18,.84);border:1px solid rgba(255,255,255,.07);
      border-radius:14px;padding:10px 28px 12px;font-size:36px;font-weight:600;line-height:1.3;color:{MUTED};box-shadow:0 10px 30px rgba(0,0,0,.35)}}
  </style>
  <div id="root" data-composition-id="captions" data-width="{W}" data-height="{H}">
    {chr(10).join("    " + x for x in items)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join("    " + x for x in tl)}
    tl.set({{}}, {{}}, {r3(total)});
    window.__timelines["captions"] = tl;
  </script>
</template>
"""


CUT90 = ["h00_intro", "h01_exec", "h05_approve", "h05b_decisions", "h09_gov", "h13_end"]


def main() -> None:
    import shutil
    import sys
    global HF
    scenes = DATA["scenes"]
    if "--cut90" in sys.argv:  # the 90-second cut: the same scenes, fewer of them, in a project of its own
        src, HF = HF, HF.parent / "hf90"
        scenes = [s for s in scenes if s["id"] in CUT90]
        (HF / "assets" / "shots").mkdir(parents=True, exist_ok=True)
        (HF / "assets" / "vo").mkdir(parents=True, exist_ok=True)
        shutil.copytree(src / "assets" / "fonts", HF / "assets" / "fonts", dirs_exist_ok=True)
        for f in ("package.json", "hyperframes.json", "AGENTS.md"):
            shutil.copy(src / f, HF / f)
        shutil.copy(src / "assets" / "music.mp3", HF / "assets" / "music.mp3")
        for sc in scenes:
            shutil.copy(src / sc["vo"], HF / sc["vo"])
            for st in sc["states"]:
                shutil.copy(src / st["img"], HF / st["img"])
    (HF / "compositions").mkdir(exist_ok=True)
    starts, t = {}, 0.0
    for sc in scenes:
        starts[sc["id"]] = r3(t)
        t += sc["dur"]
    total = r3(t)
    hosts, audio = [], []
    for i, sc in enumerate(scenes):
        nxt = scenes[i + 1] if i + 1 < len(scenes) else None
        body = end_html(sc) if sc["id"] == "h13_end" else scene_html(sc, i, nxt)
        (HF / "compositions" / f"{sc['id']}.html").write_text(body, encoding="utf-8")
        hosts.append(f'<div id="{sc["id"]}" data-composition-id="{sc["id"]}" data-composition-src="compositions/{sc["id"]}.html" '
                     f'data-start="{starts[sc["id"]]}" data-duration="{sc["dur"]}" data-track-index="1" data-track-kind="graphics" '
                     f'data-width="{W}" data-height="{H}"></div>')
        audio.append(f'<audio id="vo-{sc["id"]}" class="clip" src="{sc["vo"]}" data-start="{r3(starts[sc["id"]] + LEAD_IN)}" '
                     f'data-duration="{r3(sc["vo_len"] - 0.06)}" data-track-index="3" data-volume="1"></audio>')
    (HF / "compositions" / "captions.html").write_text(captions_html(starts, total, scenes), encoding="utf-8")
    music = ""
    if (HF / "assets" / "music.mp3").exists():
        import subprocess
        mlen = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                     str(HF / "assets" / "music.mp3")], capture_output=True, text=True).stdout.strip())
        music = (f'<audio id="music" class="clip" src="assets/music.mp3" data-start="0" data-duration="{r3(min(total, mlen) - 0.05)}" '
                 f'data-track-index="4" data-volume="0.14" data-fade-in="1.5" data-fade-out="4"></audio>')
    index = f"""<!doctype html>
<html lang="he">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1920, height=1080" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: 1920px; height: 1080px; overflow: hidden; background: {GROUND}; }}
      #ground {{ position: absolute; inset: 0; background: {GROUND}; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{total}" data-width="{W}" data-height="{H}">
      <div id="ground"></div>
      {chr(10).join("      " + h for h in hosts)}
      <div id="captions" data-composition-id="captions" data-composition-src="compositions/captions.html" data-start="0" data-duration="{total}"
           data-track-index="2" data-track-kind="captions" data-width="{W}" data-height="{H}" style="z-index:5"></div>
      {chr(10).join("      " + a for a in audio)}
      {music}
    </div>
    <script>
      window.__timelines["main"] = gsap.timeline({{ paused: true }});
    </script>
  </body>
</html>
"""
    (HF / "index.html").write_text(index, encoding="utf-8")
    print(f"built {len(scenes)} scenes, {total:.1f}s")


if __name__ == "__main__":
    main()
