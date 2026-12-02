# Browser tests (tests/ui)

Playwright (sync API) + pytest. Each run starts its **own** server on a free port against a fresh temp
data dir, so the demo state in `data/` and the server on :8600 are never touched. The server
generates its 90-day simulated history at startup (about a second, seasonal sea curve, no network).

## Run

The suite is opt-in: plain `pytest -q` runs only the backend tests (the `ui` marker is deselected in
`pyproject.toml`), and stays green on a machine without browsers.

Windows, this repo's setup (Playwright lives in the global Python, the app's deps in `.venv`):

```powershell
# once, if missing: python -m pip install playwright pytest ; python -m playwright install chromium
python -m pytest -m ui tests/ui -q
```

The test process runs under the global Python; the server subprocess runs under `.venv\Scripts\python.exe`
when it exists. Override with `PLANT_UI_SERVER_PYTHON=<path to python>`.

One environment for both (CI, Linux):

```bash
pip install -e ".[dev,ui]"
python -m playwright install --with-deps chromium
python -m pytest -m ui tests/ui -q
```

If Playwright or Chromium is missing, every UI test is **skipped**, not failed.

## What the server runs with

`PLANT_NO_ENV_FILE=1` (the git-ignored `.env` is not read), no `ANTHROPIC_*` key or profile,
`ANTHROPIC_BASE_URL` pointed at a closed local port, `PLANT_AGENT_LLM=0`, `PLANT_LLM_SCREEN=0`,
`PLANT_OFFLINE=1`, `PLANT_OPCUA=0`, `PLANT_TICKER=0`, `PLANT_DEMO_CONTROLS=1`, `PLANT_CMMS=demo`.
The browser may only reach the test server. The server is stopped by PID at the end.

## Covered

- `test_views.py`: every view in the `VIEWS` list of `web/hub.js` (read from the file, so a new view is
  picked up) loads for an engineer with no uncaught JS error, no failed `/api/` response, and content.
  The nav and the `<section>`s match that list.
- `test_dead_clicks.py`: every visible button, link, select and pointer element in each view changes the
  DOM, navigates, opens a dialog, shows a toast, scrolls or sends a request. Links to the other static
  pages (`PAGE_LINKS`, e.g. "איך זה עובד") are fetched and must answer 200 instead of being clicked;
  `#/view` links must name a real view. Dead clicks already found and not yet fixed are listed in
  `KNOWN_DEAD` and reported as warnings; delete an entry once the UI is fixed.
- `test_roles.py`: no API without sign-in; a viewer's writes get 403; an operator cannot approve; a
  viewer gets no "run now", no reset, no decide button.
- `test_decisions.py`: walk the six steps of a decision, decide, it moves to "decided"; an operator
  proposes an automation for the bottleneck and an engineer approves it; an engineer who proposed gets
  409 from the API, the UI explains, a second engineer approves.
- `test_screens.py`: the data-security filter row counts match `data/data_sources.json`; interview
  mode (90 s / 3 min / 5 min, next, previous, arrow keys, notes) with no JS errors.

## Deliberately not covered

Anything that calls a language model: the assistant chat and its example chips, document Q&A, agent
"הפעל עכשיו", "+24 שעות" (agents run on plant time). Also not clicked: kill switch, pause, demo reset,
logout, work-order approve/reject, print. State the tests need is created through non-model endpoints.
The 3D view is checked for errors only, not for what it draws.
