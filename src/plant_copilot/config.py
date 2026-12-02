"""Paths and settings. Everything can be overridden with environment variables."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Optional .env next to the project (ANTHROPIC_API_KEY, AIRTABLE_TOKEN, AIRTABLE_BASE_ID).
# Real environment variables win. The file is git-ignored.
# keys-setup.txt is the same template filled in place (also git-ignored). Empty values are skipped,
# so an empty line in one file never hides a value in the other.
# PLANT_NO_ENV_FILE=1 skips both files (the UI test server runs with no key on purpose).
for _env in () if os.environ.get("PLANT_NO_ENV_FILE") == "1" else (ROOT / ".env", ROOT / "keys-setup.txt"):
    if not _env.exists():
        continue
    for _line in _env.read_text(encoding="utf-8").splitlines():
        if "=" in _line and not _line.lstrip().startswith("#"):
            _k, _v = _line.split("=", 1)
            _v = _v.strip().strip('"').strip("'")
            if _v and not os.environ.get(_k.strip()):
                os.environ[_k.strip()] = _v
DATA_DIR = Path(os.environ.get("PLANT_DATA_DIR", ROOT / "data"))
DB_PATH = Path(os.environ.get("PLANT_DB", DATA_DIR / "historian.db"))
AUDIT_PATH = Path(os.environ.get("PLANT_AUDIT", DATA_DIR / "audit.jsonl"))
MANUAL_PATH = Path(os.environ.get("PLANT_MANUAL", DATA_DIR / "om_manual.md"))
WEB_DIR = ROOT / "web"
PROCUREMENT_PATH = Path(os.environ.get("PLANT_PROCUREMENT", ROOT / "data" / "procurement.json"))
EVAL_PATH = ROOT / "evals" / "scenarios.json"
IMPLEMENTATION_PATH = ROOT / "data" / "implementation.json"
DAILY_BUDGET_USD = float(os.environ.get("PLANT_DAILY_BUDGET_USD", "5"))
# Example business figures, shown on screen as examples, to be replaced with the site's own:
ENERGY_TARIFF_ILS_KWH = float(os.environ.get("PLANT_TARIFF_ILS_KWH", "0.45"))
PERMIT_PATH = ROOT / "data" / "permit.json"

# Fictional plant, located off the Palmachim coast so the real sea data matches.
PLANT_NAME = "מתקן התפלה חוף-דמה (בדיוני)"
LATITUDE, LONGITUDE = 31.93, 34.68
TRAINS = ("A", "B")

# Simulated history length and live speed (one simulated hour per tick).
HISTORY_DAYS = int(os.environ.get("PLANT_HISTORY_DAYS", "90"))
TICK_SECONDS = float(os.environ.get("PLANT_TICK_SECONDS", "3"))
# The live clock replays real sea hours ahead of the history. Ending the history this many days ago
# leaves (days + the 7-day forecast) x 24 x TICK_SECONDS of live demo before real data runs out (~17 min).
LIVE_HEADROOM_DAYS = int(os.environ.get("PLANT_LIVE_HEADROOM_DAYS", "7"))

# Claude
MODEL = os.environ.get("PLANT_MODEL", "claude-opus-5-5")
EFFORT = os.environ.get("PLANT_EFFORT", "medium")
# USD per 1M tokens (input, output, cache read). Source: Anthropic pricing, Nov 2026.
PRICES = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}

# Airtable (optional). Without a token, work orders stay in the local database.
AIRTABLE_TOKEN = os.environ.get("AIRTABLE_TOKEN", "")
AIRTABLE_BASE = os.environ.get("AIRTABLE_BASE_ID", "")
AIRTABLE_TABLE = os.environ.get("AIRTABLE_TABLE", "Work Orders")

# Governance: highest classification level the tools may return.
MAX_LEVEL = os.environ.get("PLANT_MAX_LEVEL", "internal")
