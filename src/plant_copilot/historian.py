"""Read-only access to the historian.

The database is opened with SQLite's ``mode=ro`` URI, so a write from any
tool fails at the driver, not only by convention. This mirrors how the tool
would run at a real plant: against a read-only replica of the historian,
never against the control system.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from . import config


_OWN: Path | None = None  # the historian this process built; it wins over the shared pointer file


def set_own(path: Path | None) -> None:
    """Called by the process that builds a historian. A second server started on the same data
    directory rewrites data/current_db.txt; without this the first server would follow the pointer
    and silently start reading the other server's history."""
    global _OWN
    _OWN = Path(path) if path else None


def current_path() -> Path:
    """This process's own historian if it built one, else the one data/current_db.txt points at
    (how a separate reader such as the MCP server finds the live file), else config.DB_PATH."""
    if config.DB_PATH.name == "historian.db" and _OWN and _OWN.parent == config.DATA_DIR and _OWN.exists():
        return _OWN
    ptr = config.DATA_DIR / "current_db.txt"
    if config.DB_PATH.name == "historian.db" and ptr.exists():
        p = config.DATA_DIR / ptr.read_text(encoding="utf-8").strip()
        if p.exists():
            return p
    return config.DB_PATH


def open_ro(path: Path | None = None) -> sqlite3.Connection:
    path = Path(path or current_path())
    if not path.exists():
        raise FileNotFoundError(f"historian not found: {path}. Run: python -m plant_copilot init")
    con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def rows(con: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def meta(con: sqlite3.Connection) -> dict[str, str]:
    return {r["key"]: r["value"] for r in con.execute("SELECT key, value FROM meta")}


def latest_ts(con: sqlite3.Connection) -> str:
    return con.execute("SELECT MAX(ts) FROM readings").fetchone()[0]
