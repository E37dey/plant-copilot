"""Where plant history comes from: one small interface, three sources.

The analytics read a SQLite copy today. A real site would read its historian.
This module shows the seam:

  SQLiteHistorian   the local read-only copy (what the demo runs on)
  OpcUaHistorian    OPC UA Historical Access (HistoryRead) from the plant gateway,
                    working here against the demo gateway
  PIWebAPIHistorian AVEVA PI Web API (REST, /streams/{webId}/recorded). Written to the
                    published API shape but NOT tested against a real PI server.

crosscheck() reads the same tag from SQLite and from OPC UA history and compares
them: the test that the two paths agree before anyone trusts the second one.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from typing import Protocol

from . import historian
from .opcua_link import ENDPOINT, PLANT_TZ, TAGS, read_history

COLUMN_OF = {tag: col for tag, col in TAGS.items() if tag != "Status"}


class HistorianSource(Protocol):
    name: str

    def series(self, train: str, tag: str, start: datetime, end: datetime) -> list[tuple[str, float]]:
        """Hourly values of one tag, (local ISO hour, value), oldest first."""


class SQLiteHistorian:
    name = "sqlite"

    def series(self, train, tag, start, end):
        col = COLUMN_OF[tag]
        con = historian.open_ro()
        try:
            rows = con.execute(f"SELECT ts, {col} FROM readings WHERE train=? AND ts>=? AND ts<=? ORDER BY ts",
                               (train, start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes"))).fetchall()
        finally:
            con.close()
        return [(r[0], float(r[1])) for r in rows if r[1] is not None]


class OpcUaHistorian:
    name = "opcua-ha"

    def __init__(self, endpoint: str = ENDPOINT):
        self.endpoint = endpoint

    def series(self, train, tag, start, end):
        s = start.replace(tzinfo=PLANT_TZ)
        e = end.replace(tzinfo=PLANT_TZ)
        return read_history(train, tag, s, e, self.endpoint)


class PIWebAPIHistorian:
    """PI Web API recorded values. Needs PI_WEB_API_URL and a map from (train, tag) to webId
    (PI_WEB_IDS as JSON). Untested: there is no PI server in this demo."""
    name = "pi-web-api"

    def __init__(self, base: str | None = None, web_ids: dict | None = None, token: str | None = None):
        self.base = (base or os.environ.get("PI_WEB_API_URL", "")).rstrip("/")
        self.web_ids = web_ids or json.loads(os.environ.get("PI_WEB_IDS", "{}"))
        self.token = token or os.environ.get("PI_WEB_API_TOKEN")

    def series(self, train, tag, start, end):
        if not self.base:
            raise RuntimeError("PI Web API is not configured (PI_WEB_API_URL)")
        web_id = self.web_ids[f"{train}.{tag}"]
        q = urllib.parse.urlencode({"startTime": start.isoformat(), "endTime": end.isoformat(),
                                    "selectedFields": "Items.Timestamp;Items.Value"})
        req = urllib.request.Request(f"{self.base}/streams/{web_id}/recorded?{q}")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=15) as r:
            items = json.load(r).get("Items", [])
        return [(i["Timestamp"][:16], float(i["Value"])) for i in items if isinstance(i.get("Value"), (int, float))]


def crosscheck(train: str = "B", tag: str = "FeedPressure_bar", hours: int = 48,
               end: datetime | None = None) -> dict:
    """Same tag from SQLite and from OPC UA history: do they agree hour by hour?"""
    if end is None:
        con = historian.open_ro()
        try:
            end = datetime.fromisoformat(historian.latest_ts(con))
        finally:
            con.close()
    start = end - timedelta(hours=hours)
    a = dict(SQLiteHistorian().series(train, tag, start, end))
    b = dict(OpcUaHistorian().series(train, tag, start, end))
    common = sorted(set(a) & set(b))
    diff = max((abs(a[t] - b[t]) for t in common), default=None)
    return {"train": train, "tag": tag, "window": [start.isoformat(timespec="minutes"), end.isoformat(timespec="minutes")],
            "sqlite_points": len(a), "opcua_points": len(b), "matched_hours": len(common),
            "max_abs_diff": diff, "agree": bool(common) and diff is not None and diff < 1e-6}
