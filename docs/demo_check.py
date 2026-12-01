"""Dry run of the live demo path, against the running dashboard. Run it on the interview machine.

  start:  PLANT_TICKER=0 PLANT_DEMO_CONTROLS=1 PLANT_CMMS=demo python -m plant_copilot web
  then:   python docs/demo_check.py            (add --ask to also ask Claude one question, about a cent)

Every step of the 3-minute path is called the way the screen calls it, and timed. Anything red means:
fix it, or use the backup video (docs/video/plant_copilot_demo.mp4).
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8600"
rows: list[tuple[str, bool, float, str]] = []


def call(path: str, token: str | None = None, body: dict | None = None, method: str | None = None):
    h = {"Content-Type": "application/json"} | ({"Authorization": "Bearer " + token} if token else {})
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers=h, method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=180) as r:
            raw = r.read()
            return r.status, (json.loads(raw) if raw[:1] in (b"{", b"[") else raw)
    except urllib.error.HTTPError as e:
        return e.code, {}


def step(name: str, fn) -> object:
    t0 = time.perf_counter()
    try:
        ok, note, val = fn()
    except Exception as e:  # a crash is a failed step, not a crashed check
        ok, note, val = False, f"{type(e).__name__}: {e}", None
    rows.append((name, ok, time.perf_counter() - t0, note))
    return val


def login(user: str, pin: str) -> str:
    return call("/api/login", body={"user": user, "pin": pin})[1]["token"]


def main() -> int:
    step("server answers, sign-in screen works", lambda: (call("/api/users")[0] == 200, "", None))
    step("API closed without sign-in", lambda: (call("/api/status")[0] == 401, "401 as expected", None))
    dana = step("sign in as dana (operator)", lambda: (True, "", login("dana", "1111")))
    info = step("plant info", lambda: (lambda r: (r[0] == 200, f"clock {r[1].get('clock')} · CMMS {r[1].get('cmms')}"
                                                   f" · demo clock {'on' if r[1].get('demo_controls') else 'off'}", r[1]))(
        call("/api/info", dana)))
    dec = step("decisions load", lambda: (lambda r: (r[0] == 200 and r[1]["count"] > 0,
                                                     f"{r[1]['count']} decisions", r[1]))(call("/api/decisions", dana)))
    step("what-if answers", lambda: (lambda r: (r[0] == 200 and "date" in r[1], r[1].get("date", ""), None))(
        call("/api/whatif?train=B&days=20", dana)))
    if info and info.get("demo_controls"):
        def adv():
            n = 0
            for _ in range(24):
                r = call("/api/advance?hours=1", dana, body={})
                n += r[1].get("advanced_hours", 0) if r[0] == 200 else 0
            feed = call("/api/agents?n=30", dana)[1]["feed"]
            kinds = {e["agent"] for e in feed}
            return n == 24, f"{n}/24 hours · agents seen: {', '.join(sorted(kinds)) or 'none'}", None
        step("+24 hours, agents act", adv)
    cip = next((d for d in (dec or {}).get("decisions", []) if d["kind"] == "cip"), None)
    if cip:
        step("pick the recommended CIP option", lambda: (lambda r: (r[0] == 200, r[1].get("note", ""), None))(
            call("/api/decisions/choose", dana, {"decision": cip["id"], "option": cip["recommend"]})))
    time.sleep(1.5)  # the critic reviews in the background
    yossi = step("sign in as yossi (engineer)", lambda: (True, "", login("yossi", "3333")))
    def approve():
        pend = [o for o in call("/api/workorders", yossi)[1]["orders"] if o["status"] == "PENDING"]
        if not pend:
            return True, "nothing pending (already approved earlier)", None
        o = pend[0]
        r = call(f"/api/workorders/{o['id']}/decide", yossi, {"approve": True})
        at = r[1].get("airtable_id") or r[1].get("airtable_error")
        return r[0] == 200 and r[1].get("status") == "APPROVED", f"#{o['id']} → {at}", None
    step("approve one order", approve)
    if "--ask" in sys.argv:
        step("ask Claude one question", lambda: (lambda r: (r[0] == 200 and bool(r[1].get("answer")),
                                                            f"{r[1].get('model')} · ${r[1].get('cost_usd')} · "
                                                            f"{r[1].get('seconds')}s · tools: {len(r[1].get('trace', []))}",
                                                            None))(
            call("/api/ask", dana, {"question": "מתי קו B יצטרך ניקוי, ולמה?"})))
    step("audit chain intact", lambda: (lambda r: (r[0] == 200 and r[1]["chain"]["ok"],
                                                   f"{r[1]['chain']['records']} records", None))(call("/api/audit?n=5", dana)))
    for page in ("architecture", "governance", "implementation"):
        step(f"page {page}", lambda page=page: (call(f"/static/{page}.html")[0] == 200, "", None))

    w = max(len(r[0]) for r in rows)
    for name, ok, sec, note in rows:
        print(f"{'OK ' if ok else 'FAIL'}  {name.ljust(w)}  {sec:5.1f}s  {note}")
    bad = [r for r in rows if not r[1]]
    print("\nready" if not bad else f"\n{len(bad)} step(s) failed: fix, or use the backup video")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
