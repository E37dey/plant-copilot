# Plug-in screens: how to add a screen without touching shared files

A screen is a set of files of its own. It registers itself; nobody edits `web/hub.js`, `web/index.html`,
`web/style.css`, `web/app.js` or `src/plant_copilot/web.py` to add one. The slots below already exist for
`finance`, `engbom`, `sites` and `chem`.

## Files of a screen named `<name>`

| File | What goes in it |
|---|---|
| `src/plant_copilot/<name>.py` | the logic: deterministic code, no model calls |
| `src/plant_copilot/<name>_api.py` | `router = APIRouter(prefix="/api/<name>", tags=["<name>"])`; `web.py` includes it by name if the module exists |
| `tests/test_<name>.py` | pytest, own temp data dir |
| `data/<name>*.json` | synthetic input data, each file with a `_note` saying it is synthetic and what it was derived from |
| `web/px_<name>.js` | the screen: one call to `Hub.registerView({...})` |
| `web/px_<name>.css` | its styles; every class starts with `px-<3 letters>-` |

`web/index.html` already loads `px_<name>.css` and `px_<name>.js` (after `hub.js`).

## Front end

```js
(() => {
  const P = () => window.PC;            // api(path, opts), esc, num, ils, toast(title, body, tone), me {name, role}
  const { svg, tile, modal, outcome, openApproval, icons } = Hub.ui;
  Hub.registerView({
    id: "finance", title: "כספים", sub: "one line under the title",
    icon: "M3 17l6-6 4 4 8-8",          // an SVG path, 24x24, stroke only
    after: "roi",                        // the screen it follows in the side navigation
    modes: ["m5"],                       // interview modes that include it
    tour: ["short name", "what the presenter says", "presenter note"],
    html: `<div id="fnKpis" class="kpi-row k4"></div> ...`,   // the section's markup
    load: async () => { const d = await P().api("/api/finance"); ... },
  });
})();
```

- Reuse the existing look: `kpi-row k4` + `Hub.ui.tile(iconPath, label, value, note, tone)`, `card`, `card-h band`
  with `<h2>` and `<span class="hint">`, `row`, `chip`, `qt` tables inside `<div class="tbl-wrap">`, `small muted`,
  `chart-box` with a `<canvas>` (Chart.js is global as `Chart`; look at how `web/hub.js` builds its charts and
  copy the options so colours and fonts match). Read `loaders.auto`, `loaders.datasec` and `loaders.byod` in
  `web/hub.js` as examples before writing markup.
- Every string that comes from the server goes through `P().esc(...)`. Numbers go through `P().num(...)`.
- New element ids and `data-*` attributes are prefixed with the screen's letters (`fn...`, `data-fn-...`). Generic
  names collided before (`.tag`, `.bar`, `.gate`, `.dot`, `.runs`, `data-mode`).
- An action that creates something must show what happened, not only a toast: call
  `outcome(title, [{l, note, state: "done"|"now"|"next"}], bodyHtml, [{href: "#/approvals", focus: "<item id>", label}])`
  (see the handler for `[data-propose]` in `web/hub.js`).
- The screen must fit a phone: at 390 px wide nothing may be wider than the screen. `web/style.css` ends with the
  phone rules; add your own `@media (max-width:700px)` rules to your css if your grids need them.

## Back end

- Auth: every `/api/*` route already requires a signed-in user (the gate in `web.py`). For the role, copy the
  helpers at the top of `src/plant_copilot/byod_api.py` (`_user`, `_engineer`): viewer reads, operator proposes,
  engineer approves.
- Nothing in a plug-in changes the plant or sends anything out. A recommendation that would change something
  (a dose, a setpoint, a quote that leaves the company, a report that goes to management) becomes a request in
  the approvals center: `approvals.create(kind, origin, proposed_by, title, request, evidence, risk, affected,
  action, ref=...)`. Kinds already registered: `finance_report`, `quote`, `dosing`, `setpoint`. The person who
  proposed cannot approve (enforced in `approvals.decide`).
- Every write is audited: `governance.audit(tool, args, result, caller, ms)` (see `byod_api.py`).
- Plant time: `agents.TICK_HOOKS.append(fn)` where `fn(clock: datetime)` runs after every simulated hour.
  Demo reset: `hub.RESET_HOOKS.append(fn)` where `fn(keep: Path)` gets the backup folder; clear your runtime
  state there (copy it to `keep` first).
- Runtime state goes under `config.DATA_DIR` (it is a temp folder in tests). Static synthetic inputs go under
  `config.ROOT / "data"`.
- The plant's own numbers come from the existing tools, never from a second copy: `from .web import T` is not
  available to you (circular); use `tools.call("<tool>", {...}, caller="plugin:<name>")` or the functions in
  `analytics.py` with `historian.open_ro()`. `tools.BY_NAME` lists the tools.

## Honesty rules (the whole demo stands on them)

- Synthetic data is labelled as synthetic on the screen. An estimate is labelled as an estimate. A number is
  either computed by code from data that is shown, or it is not on the screen.
- Money figures that depend on a tariff use the official one from `tariff.py` and say so, or are labelled
  "example".
- Never name a real plant or a real company next to synthetic data.
- When something cannot be computed, the screen says what is missing and why.
- Hebrew UI text: natural, short, masculine form, no em-dash, no emoji; technical terms stay in English.

## Running and looking at your screen

Never start a server from the repository root by hand and never touch the demo server on port 8600 or its
`data/`. Use the isolated server the browser tests use (temp data dir, free port, no API key, no model calls):

```python
import sys, tempfile
from pathlib import Path
sys.path.insert(0, "tests/ui")
from uihelp import Server          # run with the GLOBAL python (it has Playwright); the server itself uses .venv
srv = Server(Path(tempfile.mkdtemp())).start()
try:
    base = srv.base                # e.g. http://127.0.0.1:53211
    tok = srv.api.token("engineer")   # roles: viewer, operator, engineer, engineer2
    ...                            # Playwright: sign in through #gateUser / #gatePin, go to #/<name>, screenshot
finally:
    srv.stop()
```

Sign-in in the page: `#gate` appears, `select_option("#gateUser", "yossi")`, `fill("#gatePin", "3333")`, click
`#gateForm button[type=submit]`, wait for `#execKpis .kpi`. Users: yossi 3333 and eiliya 2222 (engineers),
dana 1111 (operator), noa 4444 (viewer).

Tests: `.venv\Scripts\python -m pytest -q` from the repository root with `PYTHONPATH=src` (the global python
lacks the dependencies).
