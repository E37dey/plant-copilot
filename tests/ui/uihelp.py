"""Helpers shared by the UI tests: the view list read from hub.js, a tiny JSON API client,
the throwaway server, and a page wrapper that records JS errors and failed /api/ calls.

Nothing here imports Playwright at module level, so `pytest -q` on a machine without it
can still collect (and deselect) the UI tests.
"""

from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
HUB_JS = WEB / "hub.js"

# Demo logins (README and data/users.json). Test values only.
USERS = {"engineer": ("yossi", "3333"), "engineer2": ("eiliya", "2222"),
         "operator": ("dana", "1111"), "viewer": ("noa", "4444")}

# The real demo server. The suite never talks to it.
DEMO_PORT = 8600
# A laptop screen. 1920x1080 makes the software-rendered 3D view several times slower headless.
VIEWPORT = {"width": 1440, "height": 900}


# ---------------------------------------------------------------- read the app's own lists
def read_views(path: Path = HUB_JS) -> list[str]:
    """The view ids in the order of the VIEWS list in hub.js, so a new view is tested without editing tests."""
    src = path.read_text(encoding="utf-8")
    m = re.search(r"const\s+VIEWS\s*=\s*\[(.*?)\n\s*\];", src, re.S)
    if not m:
        return []
    return re.findall(r'^\s*\[\s*"([A-Za-z0-9_-]+)"\s*,', m.group(1), re.M)


def read_modes(path: Path = HUB_JS) -> dict[str, list[str]]:
    """Interview mode id -> list of views, from the MODES object in hub.js."""
    src = path.read_text(encoding="utf-8")
    m = re.search(r"const\s+MODES\s*=\s*\{(.*?)\};", src, re.S)
    if not m:
        return {}
    return {k: re.findall(r'"([^"]+)"', v) for k, v in re.findall(r"(\w+)\s*:\s*\[([^\]]*)\]", m.group(1))}


def data_source_counts() -> dict[str, int]:
    src = json.loads((ROOT / "data" / "data_sources.json").read_text(encoding="utf-8"))["sources"]
    out: dict[str, int] = {"": len(src)}
    for s in src:
        out[s["status"]] = out.get(s["status"], 0) + 1
    return out


# ---------------------------------------------------------------- JSON API client (stdlib only)
class Api:
    def __init__(self, base: str):
        self.base = base
        self._tokens: dict[str, str] = {}

    def call(self, method: str, path: str, body: dict | None = None, token: str | None = None) -> tuple[int, dict]:
        data = json.dumps(body).encode("utf-8") if body is not None else (b"" if method == "POST" else None)
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                raw = r.read().decode("utf-8")
                return r.status, (json.loads(raw) if raw else {})
        except urllib.error.HTTPError as e:
            raw = e.read().decode("utf-8", "replace")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"detail": raw}

    def token(self, role: str) -> str:
        if role not in self._tokens:
            user, pin = USERS[role]
            st, r = self.call("POST", "/api/login", {"user": user, "pin": pin})
            assert st == 200, (st, r)
            self._tokens[role] = r["token"]
        return self._tokens[role]

    def as_(self, role: str, method: str, path: str, body: dict | None = None) -> tuple[int, dict]:
        return self.call(method, path, body, self.token(role))

    def name(self, role: str) -> str:
        return self.as_(role, "GET", "/api/me")[1]["name"]

    def reset_demo(self) -> None:
        st, r = self.as_("engineer", "POST", "/api/demo/reset", {})
        assert st == 200, (st, r)


# ---------------------------------------------------------------- the throwaway server
def free_port() -> int:
    for _ in range(20):
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        if port != DEMO_PORT:
            return port
    raise RuntimeError("no free port")


def server_python() -> str:
    """PLANT_UI_SERVER_PYTHON, else the repo's .venv, else the interpreter running the tests.
    Locally the tests can run under a Python that has Playwright while the server keeps the venv."""
    env = os.environ.get("PLANT_UI_SERVER_PYTHON")
    if env:
        return env
    for p in (ROOT / ".venv" / "Scripts" / "python.exe", ROOT / ".venv" / "bin" / "python"):
        if p.exists():
            return str(p)
    return sys.executable


def server_env(data_dir: Path) -> dict:
    """A clean environment: no inherited PLANT_*, ANTHROPIC_* or AIRTABLE_* settings, no .env file,
    no API key, and the SDK pointed at a closed local port, so no request can reach a paid model."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PLANT_", "ANTHROPIC_", "AIRTABLE_"))}
    no_cfg = data_dir / "_no_anthropic_config"
    no_cfg.mkdir(exist_ok=True)
    env.update({
        "PYTHONPATH": str(ROOT / "src"),
        "PYTHONIOENCODING": "utf-8",
        "PLANT_DATA_DIR": str(data_dir),
        "PLANT_NO_ENV_FILE": "1",          # never read the git-ignored .env / keys-setup.txt
        "PLANT_HOST": "127.0.0.1",
        "PLANT_TICKER": "0",               # the plant clock stands still: deterministic screens
        "PLANT_DEMO_CONTROLS": "1",        # /api/demo/reset between state-changing tests
        "PLANT_CMMS": "demo",              # approved orders go to a local file in the temp dir
        "PLANT_OFFLINE": "1",              # seasonal sea curve, no Open-Meteo call; offline answer bank
        "PLANT_OPCUA": "0",                # no OPC UA port next to the real demo
        "PLANT_AGENT_LLM": "0",            # agents write from templates
        "PLANT_LLM_SCREEN": "0",           # no model-based injection screen
        "PLANT_MANUAL": str(ROOT / "data" / "om_manual.md"),
        "ANTHROPIC_API_KEY": "",
        "ANTHROPIC_AUTH_TOKEN": "",
        "ANTHROPIC_BASE_URL": "http://127.0.0.1:9",   # discard port: any call that slips through fails fast
        "ANTHROPIC_CONFIG_DIR": str(no_cfg),          # no `ant auth login` profile either
        "AIRTABLE_TOKEN": "",
    })
    return env


class Server:
    def __init__(self, data_dir: Path):
        self.data_dir = data_dir
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        assert self.port != DEMO_PORT
        self.log_path = data_dir / "server.log"
        self.proc: subprocess.Popen | None = None
        self.api = Api(self.base)

    def start(self, timeout: float = 120) -> "Server":
        log = open(self.log_path, "wb")
        self.proc = subprocess.Popen([server_python(), "-m", "plant_copilot", "web", str(self.port)],
                                     cwd=str(ROOT), env=server_env(self.data_dir), stdout=log, stderr=subprocess.STDOUT)
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise RuntimeError(f"UI test server exited early ({self.proc.returncode}):\n{self.log_tail()}")
            try:
                with urllib.request.urlopen(self.base + "/api/users", timeout=2) as r:
                    if r.status == 200:
                        return self
            except OSError:
                pass
            time.sleep(0.3)
        self.stop()
        raise RuntimeError(f"UI test server did not answer in {timeout}s:\n{self.log_tail()}")

    def stop(self) -> None:
        """Stops exactly the process this object started, by its PID."""
        p, self.proc = self.proc, None
        if not p or p.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(p.pid), "/T", "/F"], capture_output=True)
        else:
            p.terminate()
        try:
            p.wait(timeout=15)
        except subprocess.TimeoutExpired:
            p.kill()

    def log_tail(self, n: int = 40) -> str:
        try:
            return "\n".join(self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
        except OSError:
            return ""


# ---------------------------------------------------------------- page wrapper
class HubPage:
    """One signed-in browser tab. Records uncaught JS errors and failed /api/ responses."""

    def __init__(self, context, base: str):
        self.context, self.base = context, base
        # hermetic: only the test server answers (web fonts and any other outside host are refused)
        context.route(re.compile(r"^(?!" + re.escape(base) + r")https?://"), lambda route: route.abort())
        self.page = context.new_page()
        self.errors: list[str] = []
        self.failed_api: list[str] = []
        self.inflight: set = set()
        self.last_net = time.monotonic()
        self.requests: list[str] = []
        self.side_effects = 0   # dialogs, popups, downloads, file choosers
        pg = self.page
        pg.on("pageerror", lambda e: self.errors.append((getattr(e, "stack", None) or str(e))[:600]))
        pg.on("request", self._on_request)
        pg.on("requestfinished", self._on_done)
        pg.on("requestfailed", self._on_failed)
        pg.on("response", self._on_response)
        pg.on("dialog", self._on_dialog)
        pg.on("download", lambda d: self._bump())
        pg.on("filechooser", lambda f: self._bump())
        pg.on("popup", self._on_popup)

    # -- event handlers
    def _bump(self, *_):
        self.side_effects += 1

    def _on_dialog(self, d):
        self._bump()
        try:
            d.dismiss()
        except Exception:
            pass

    def _on_popup(self, p):
        self._bump()
        try:
            p.close()
        except Exception:
            pass

    def _same_origin(self, url: str) -> bool:
        return url.startswith(self.base)

    def _on_request(self, r):
        if self._same_origin(r.url):
            self.inflight.add(r)
            self.requests.append(r.url[len(self.base):].split("?")[0])
            self.last_net = time.monotonic()

    def _on_done(self, r):
        self.inflight.discard(r)
        self.last_net = time.monotonic()

    def _on_failed(self, r):
        self.inflight.discard(r)
        self.last_net = time.monotonic()
        if "/api/" in r.url and self._same_origin(r.url):
            fail = r.failure or ""
            if "ERR_ABORTED" not in str(fail):
                self.failed_api.append(f"{r.method} {r.url[len(self.base):]} -> network: {fail}")

    def _on_response(self, resp):
        if "/api/" in resp.url and self._same_origin(resp.url) and resp.status >= 400:
            self.failed_api.append(f"{resp.request.method} {resp.url[len(self.base):]} -> {resp.status}")

    # -- actions
    def login(self, role: str) -> "HubPage":
        user, pin = USERS[role]
        pg = self.page
        pg.goto(self.base + "/")
        pg.wait_for_selector("#gate:not([hidden])", timeout=30000)
        pg.wait_for_function("document.querySelectorAll('#gateUser option').length > 0", timeout=15000)
        pg.select_option("#gateUser", user)
        pg.fill("#gatePin", pin)
        pg.click("#gateForm button[type=submit]")
        pg.wait_for_selector("#execKpis .kpi", timeout=30000)
        self.settle()
        self.clear()   # calls made before sign-in answer 401 on purpose
        return self

    def clear(self) -> None:
        self.errors.clear()
        self.failed_api.clear()

    def settle(self, quiet_ms: int = 400, timeout_ms: int = 15000) -> bool:
        """Wait until no same-origin request is in flight and none started for `quiet_ms`."""
        t0 = time.monotonic()
        while True:
            self.page.wait_for_timeout(50)
            now = time.monotonic()
            if not self.inflight and (now - self.last_net) * 1000 >= quiet_ms:
                return True
            if (now - t0) * 1000 > timeout_ms:
                return False

    def go(self, view: str, settle: bool = True, quiet_ms: int = 400) -> None:
        # a dialog left open by an earlier step would cover the next click
        self.page.evaluate("() => { const m = document.getElementById('mdl'); if (m) m.hidden = true; }")
        # same view again: no hashchange fires, so ask the hub to show (and reload) it
        self.page.evaluate("v => { if (location.hash === '#/' + v && window.Hub) Hub.show(v); else location.hash = '#/' + v; }", view)
        self.page.wait_for_selector(f'section.view[data-view="{view}"]:not([hidden])', timeout=10000)
        if settle:
            self.settle(quiet_ms=quiet_ms)

    def hash(self) -> str:
        return self.page.evaluate("location.hash")

    def close(self) -> None:
        try:
            self.page.goto("about:blank")  # stop the 3D render loop first: closing is much faster
            self.context.close()
        except Exception:
            pass
