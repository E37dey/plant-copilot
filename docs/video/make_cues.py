"""Word start times for every narration clip, so the recorder can click on the spoken word.

  python docs/video/make_cues.py            ->  docs/video/cues.json
  python docs/video/make_cues.py hub        ->  docs/video/hub/cues.json  (the Hub video)

Uses faster-whisper with the Hebrew-tuned ivrit-ai large-v3-turbo model (CPU, a minute or two).
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from faster_whisper import WhisperModel

HERE = Path(__file__).resolve().parent


def main() -> None:
    model = WhisperModel("ivrit-ai/whisper-large-v3-turbo-ct2", device="cpu", compute_type="int8")
    base = HERE / sys.argv[1] if len(sys.argv) > 1 else HERE
    out = {}
    for mp3 in sorted((base / "vo").glob("*.mp3")):
        # decode with ffmpeg: the installed PyAV does not match faster-whisper's decoder call
        pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(mp3), "-f", "s16le", "-ac", "1", "-ar", "16000", "-"],
                             capture_output=True, check=True).stdout
        audio = np.frombuffer(pcm, np.int16).astype(np.float32) / 32768.0
        segs, info = model.transcribe(audio, language="he", word_timestamps=True, beam_size=5)
        words = [{"w": w.word.strip(), "t": round(w.start, 2), "e": round(w.end, 2)} for s in segs for w in s.words]
        out[mp3.stem] = {"duration": round(info.duration, 2), "words": words}
        print(mp3.stem, round(info.duration, 1), " ".join(w["w"] for w in words)[:90])
    (base / "cues.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
