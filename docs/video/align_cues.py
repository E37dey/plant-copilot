"""Put the script's own words on Whisper's timings.

Whisper hears the narration well but spells some words wrong ("יחיצה", "איוויל") and writes numbers
as digits. Captions and action cues should use the words of the script, so each script word gets the
time of the heard word it matches; words that differ share the time span of what was heard there.

  python docs/video/align_cues.py hub   ->  docs/video/hub/cues_aligned.json
"""

from __future__ import annotations

import difflib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def norm(w: str) -> str:
    return re.sub(r"[^\w%]", "", w.replace("-", "")).lower()


def align(script: str, heard: list[dict], length: float) -> list[dict]:
    sw = script.split()
    a, b = [norm(w) for w in sw], [norm(w["w"]) for w in heard]
    out: list[dict | None] = [None] * len(sw)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                h = heard[j1 + k]
                out[i1 + k] = {"w": sw[i1 + k], "t": h["t"], "e": h["e"]}
        elif tag in ("replace", "delete") and i2 > i1:
            if j2 > j1:
                t0, t1 = heard[j1]["t"], heard[j2 - 1]["e"]
            else:  # nothing heard here: squeeze between the neighbours
                t0 = heard[j1 - 1]["e"] if j1 > 0 else 0.0
                t1 = heard[j1]["t"] if j1 < len(heard) else length
            span = max(0.05, t1 - t0)
            weights = [max(1, len(w)) for w in sw[i1:i2]]
            tot, acc = sum(weights), 0.0
            for k, wgt in enumerate(weights):
                s = t0 + span * acc / tot
                acc += wgt
                out[i1 + k] = {"w": sw[i1 + k], "t": round(s, 3), "e": round(t0 + span * acc / tot, 3)}
    return [o for o in out if o]


def main() -> None:
    base = HERE / (sys.argv[1] if len(sys.argv) > 1 else "hub")
    cues = json.loads((base / "cues.json").read_text(encoding="utf-8"))
    segs = json.loads((base / "narration.json").read_text(encoding="utf-8"))["segments"]
    out = {}
    for s in segs:
        c = cues.get(s["id"])
        if not c:
            continue
        out[s["id"]] = {"duration": c["duration"], "words": align(s["text"], c["words"], c["duration"])}
    (base / "cues_aligned.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("aligned", len(out))


if __name__ == "__main__":
    main()
