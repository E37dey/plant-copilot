"""Write the PNG of each sample drawing that the engbom vision check sends to the model.

    python data\\drawings\\make_vision_images.py        (the GLOBAL python: it has Playwright)

SYNTHETIC. The picture is the plug-in's own SVG of the sample DXF (engbom.analyse_bytes, read by the repo's
.venv), the whole sheet, drawn black on white in Chromium (Playwright) and saved with an element screenshot.

Size: at most LONG_EDGE px on the long edge AND MAX_MP pixels in all (the same limits as engbom_vision.fit).
Above either, the API scales the image down by itself, and the model would not see what the page says it was
sent; so the sheet is drawn at exactly the size that is sent (about 2300 x 1630 for these sheets).

One change to the plug-in's drawing, and only this one: NUDGE moves two pipe line labels (free text, not
attributes) on the dosing sheets, where the plug-in's drawing put them on a symbol's label or under a line:
  - "DN25 PVC-U PN10" labels the pump suction riser (make_samples.py puts it at x 3410, the riser is at 3500).
    Drawn left of the riser it sat on V-209's "DN25" (rev B); it is moved to the riser's other side.
  - "DN40 PVC-U PN10" labels the suction header; the strainer S-201's drain line crossed its "PN10". It is
    moved a little left and down, clear of the drain line, the valve V-201 and its "DN40".
No tag, size or rating is added, removed or changed, and the symbols' own labels never move, so the tags and
sizes on the PNG are still the visible attributes of the DXF, and the DXF stays the truth. The script prints
every move, and every label that still touches something (CLASHES), so a new overlap is seen, not guessed.
Run it again after make_samples.py changes a DXF; a recorded run made on an older PNG is then shown with a
warning (its image hash no longer matches).
"""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
LONG_EDGE = 2576        # engbom_vision.LONG_EDGE
MAX_MP = 3_750_000      # engbom_vision.MAX_MP
CSS = ("html,body{margin:0;background:#fff}svg{display:block;background:#fff}"
       "svg line,svg polyline,svg circle{fill:none;stroke:#000;stroke-width:1.3;vector-effect:non-scaling-stroke;"
       "stroke-linecap:round;stroke-linejoin:round}svg polygon{fill:#000;stroke:none}svg text{fill:#000;stroke:none}"
       "svg .pp line,svg .pp polyline{stroke-width:2.6}svg .fr line,svg .fr polyline,svg .tb line,svg .tb polyline{stroke-width:1.1}")
DUMP = ("import json,sys;sys.path.insert(0,'src');from plant_copilot import engbom;"
        "print(json.dumps({k:engbom.analyse_bytes((engbom.samples_dir()/f).read_bytes(),{'id':k,'filename':f})['svg'] "
        "for k,(f,_) in engbom.SAMPLES.items()}))")

# sample -> pipe line label -> (dx, dy) in drawing units (SVG, y down). Only free text (g.tx) is ever moved.
_DOSING = {"DN25 PVC-U PN10": (40.0, 0.0), "DN40 PVC-U PN10": (-26.0, 4.0)}
NUDGE = {"dosing": _DOSING, "dosing_a": _DOSING}

MOVE = r"""(nudge) => {
  const out = [];
  for (const t of document.querySelectorAll('svg g.tx text')) {
    const d = nudge[t.textContent]; if (!d) continue;
    const x = +t.getAttribute('x') + d[0], y = +t.getAttribute('y') + d[1];
    t.setAttribute('x', x.toFixed(1)); t.setAttribute('y', y.toFixed(1));
    const m = /rotate\(\s*([-\d.]+)/.exec(t.getAttribute('transform') || '');
    if (m) t.setAttribute('transform', `rotate(${m[1]} ${x.toFixed(1)} ${y.toFixed(1)})`);
    out.push([t.textContent, d]);
  }
  return out;
}"""

# Every text on the sheet (labels of symbols and pipe line labels) that comes within `gap` px of another text,
# or that a line really crosses (segment against the text's box, not the line's own bounding box).
CLASHES = r"""() => {
  const svg = document.querySelector('svg'), gap = 2, pad = 1;
  const box = el => el.getBoundingClientRect();
  const near = (a, b) => Math.min(a.right, b.right) - Math.max(a.left, b.left) > -gap
                      && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > -gap;
  const segs = el => { const c = el.getScreenCTM(), P = ([x, y]) => [c.a * x + c.c * y + c.e, c.b * x + c.d * y + c.f];
    const p = el.tagName === 'line' ? [[+el.getAttribute('x1'), +el.getAttribute('y1')], [+el.getAttribute('x2'), +el.getAttribute('y2')]]
      : el.getAttribute('points').trim().split(/\s+/).map(s => s.split(',').map(Number));
    const q = p.map(P); return q.slice(1).map((b, i) => [q[i], b]); };
  const cross = (r, [[x1, y1], [x2, y2]]) => {  // Liang-Barsky
    let t0 = 0, t1 = 1; const dx = x2 - x1, dy = y2 - y1;
    for (const [p, q] of [[-dx, x1 - (r.left - pad)], [dx, (r.right + pad) - x1], [-dy, y1 - (r.top - pad)], [dy, (r.bottom + pad) - y1]]) {
      if (p === 0) { if (q < 0) return false; continue; }
      const t = q / p; if (p < 0) { if (t > t1) return false; if (t > t0) t0 = t; } else { if (t < t0) return false; if (t < t1) t1 = t; }
    }
    return true; };
  const texts = [...svg.querySelectorAll('g.sy text, g.tx text')];
  const lines = [...svg.querySelectorAll('g.sy line, g.sy polyline, g.pp line, g.pp polyline')];
  const out = [];
  texts.forEach((t, i) => {
    const r = box(t);
    texts.slice(i + 1).forEach(o => { if (near(r, box(o))) out.push(`text "${t.textContent}" / text "${o.textContent}"`); });
    if (t.closest('g.tx') && lines.some(l => segs(l).some(s => cross(r, s)))) out.push(`text "${t.textContent}" / a line`);
  });
  return out;
}"""


def venv_python() -> str:
    for p in (ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "bin" / "python"):
        if p.exists():
            return str(p)
    return sys.executable


def size_for(sw: float, sh: float) -> tuple[int, int]:
    """The pixel size of the sheet: the long edge and the pixel count both within the limits."""
    s = min(LONG_EDGE / max(sw, sh), math.sqrt(MAX_MP / (sw * sh)))
    return math.floor(sw * s), math.floor(sh * s)


def main() -> None:
    from playwright.sync_api import sync_playwright

    env = {**os.environ, "PLANT_NO_ENV_FILE": "1"}  # the drawing needs no key: never read .env or keys-setup.txt
    r = subprocess.run([venv_python(), "-c", DUMP], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", env=env)
    if r.returncode:
        sys.exit("the .venv could not draw the samples:\n" + r.stderr[-2000:])
    svgs = json.loads(r.stdout)
    files = {"dosing": "chem_dosing_skid_rev_B.png", "ro": "ro_rack_section_rev_0.png", "dosing_a": "chem_dosing_skid_rev_A.png"}
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": LONG_EDGE + 40, "height": 2000}, device_scale_factor=1)
        for key, name in files.items():
            svg = svgs[key]
            sheet = re.search(r'data-sheet="([^"]+)"', svg).group(1)
            _, _, sw, sh = (float(v) for v in sheet.split())
            w, h = size_for(sw, sh)
            svg = re.sub(r'viewBox="[^"]+"', f'viewBox="{sheet}"', svg, count=1)  # the whole sheet, as plotted
            css = CSS + f"svg{{width:{w}px;height:{h}px}}"
            page.set_content(f"<!doctype html><html><head><meta charset='utf-8'><style>{css}</style></head><body>{svg}</body></html>")
            moved = page.evaluate(MOVE, NUDGE.get(key, {}))
            if len(moved) != len(NUDGE.get(key, {})):
                sys.exit(f"{key}: a label in NUDGE was not found on the sheet ({moved})")
            page.locator("svg").first.screenshot(path=str(HERE / name))
            print(f"written: {name} ({w} x {h} = {w * h / 1e6:.2f} MP); moved: {moved or 'none'}")
            for c in page.evaluate(CLASHES):
                print("   still touching:", c)
        b.close()


if __name__ == "__main__":
    main()
