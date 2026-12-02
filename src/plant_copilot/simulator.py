"""Simulated SWRO plant that writes an hourly historian.

Two reverse-osmosis trains, 400 m3/h feed each at 45% recovery. The plant
holds permeate flow constant, so as the membranes foul, feed pressure and the
pressure drop across the vessels rise. When normalized flow has dropped far
enough the plant runs a CIP (clean in place) for 8 hours, which removes most
of the fouling. Sea temperature and wave height come from real data (sea.py).

Three faults are planted on purpose, for the analytics to find:
  1. Train A high-pressure pump loses efficiency from day 70 (energy rises).
  2. Train B's second permeate conductivity sensor drifts from day 80.
  3. An intake event on day 55 (turbidity spike, sudden fouling on both trains).

This module is the only writer. Every tool opens the database read-only.
"""

from __future__ import annotations

import math
import random
import time as _time
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import config
from .sea import Sea, hour_floor

SCHEMA = """
CREATE TABLE IF NOT EXISTS readings (
  ts TEXT NOT NULL, train TEXT NOT NULL, status TEXT NOT NULL,
  feed_flow REAL, perm_flow REAL, feed_pressure REAL, dp REAL,
  feed_cond REAL, perm_cond_1 REAL, perm_cond_2 REAL,
  feed_temp REAL, turbidity REAL, power_kw REAL, wave_m REAL, sea_source TEXT,
  vib_mm_s REAL, bearing_temp_c REAL,
  PRIMARY KEY (ts, train)
);
CREATE TABLE IF NOT EXISTS events (
  ts TEXT NOT NULL, train TEXT NOT NULL, type TEXT NOT NULL, note TEXT, operator TEXT
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS work_orders (
  id INTEGER PRIMARY KEY AUTOINCREMENT, created TEXT, train TEXT, kind TEXT,
  title TEXT, details TEXT, status TEXT, approved_by TEXT, approved_at TEXT,
  airtable_id TEXT
);
CREATE INDEX IF NOT EXISTS ix_readings_train_ts ON readings(train, ts);
"""

OPERATORS = ["דנה לוי", "יוסי כהן", "מרים אבו-חאטר", "אלכס פרידמן", "נועה בן-דוד"]

DESIGN_FEED = 400.0  # m3/h per train
RECOVERY = 0.45
DESIGN_PERM = DESIGN_FEED * RECOVERY  # 180 m3/h
FEED_TDS = 40500.0  # mg/L
CIP_TRIGGER = 0.118  # fouling fraction at which the plant cleans
CIP_HOURS = 18  # alkaline + acid with soaks and flushes, per train
NDP_REF = 16.0  # net driving pressure needed for design flux on clean membranes at 25 C
# "True" plant constants. The analytics never sees these: it learns the pump from data.
PUMP_EFF, ERD_EFF, BOOSTER_EFF, CP_FACTOR = 0.80, 0.94, 0.96, 1.08
INTAKE_EVENT_DAY = 76  # inside the default 30-day window at start
PUMP_FAULT_DAY = 70
DRIFT_DAY = 80


def tcf(temp_c: float) -> float:
    """The simulator's "true" temperature effect on permeability (1.0 at 25 C), Hydranautics form
    with 2700. The analytics does NOT use this: it normalizes with the FilmTec formula, as a plant
    would, so the two differ slightly, as a real membrane and a vendor formula do."""
    return math.exp(2700.0 * (1.0 / 298.15 - 1.0 / (273.15 + temp_c)))


@dataclass
class TrainState:
    name: str
    base_rate: float  # fouling per day in calm sea
    fouling: float = 0.02
    f_clean: float = 0.02  # fouling right after the last clean (the train's own baseline)
    irreversible: float = 0.02
    cip_left: int = 0
    hours_since_cip: int = 300
    pump_factor: float = 1.0
    drift_us: float = 0.0
    rng: random.Random = field(default_factory=random.Random)


def _new_states(seed: int) -> dict[str, TrainState]:
    return {
        "A": TrainState("A", base_rate=0.0009, fouling=0.02, f_clean=0.02, irreversible=0.02, rng=random.Random(seed + 1)),
        "B": TrainState("B", base_rate=0.0019, fouling=0.025, f_clean=0.025, irreversible=0.025, rng=random.Random(seed + 2)),
    }


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False)
    con.execute("PRAGMA journal_mode=WAL")
    con.executescript(SCHEMA)
    return con


class Simulator:
    def __init__(self, con: sqlite3.Connection, sea: Sea, start: datetime, seed: int = 7,
                 planted: bool = True, measure_hooks: list | None = None):
        self.con = con
        self.planted = planted              # the three demo faults; off in the blind test
        self.measure_hooks = measure_hooks or []  # f(rows, day) -> rows: faults the analytics was not built for
        self.sea = sea
        self.start = start
        self.states = _new_states(seed)
        self.rng = random.Random(seed)
        self.clock = start
        self.listeners = []  # callables(rows) notified on each live tick (OPC UA gateway)

    # day index since the start of history (used to schedule the planted faults)
    def day(self, ts: datetime) -> float:
        return (ts - self.start).total_seconds() / 86400.0

    def step(self, ts: datetime) -> list[tuple]:
        temp, wave, source = self.sea.at(ts)
        d = self.day(ts)
        rows = []
        intake_event = self.planted and INTAKE_EVENT_DAY <= d < INTAKE_EVENT_DAY + 0.3
        for st in self.states.values():
            r = st.rng
            turb = 0.6 + 0.5 * max(0.0, wave - 0.5) + r.gauss(0, 0.05)
            if intake_event:
                turb += 5.0
            # planted faults
            if self.planted and st.name == "A" and d >= PUMP_FAULT_DAY:
                st.pump_factor = max(0.93, 1.0 - 0.0035 * (d - PUMP_FAULT_DAY))
            if self.planted and st.name == "B" and d >= DRIFT_DAY:
                st.drift_us = min(45.0, 3.0 * (d - DRIFT_DAY))

            status = "RUN"
            if st.cip_left > 0:
                status = "CIP"
                st.cip_left -= 1
                if st.cip_left == 0:
                    st.irreversible += 0.004
                    st.fouling = st.irreversible
                    st.f_clean = st.fouling
                    st.hours_since_cip = 0
            else:
                rate = st.base_rate / 24.0 * (1.0 + 0.6 * max(0.0, wave - 1.0)) * (1.0 + 0.04 * (temp - 22))
                st.fouling += max(0.0, rate + r.gauss(0, rate * 0.3))
                if intake_event:
                    st.fouling += 0.0017
                st.hours_since_cip += 1
                # The operators clean on the same rule the O&M manual states (OM-3.1), measured against
                # the train's own state after its last clean: flow -10% or pressure drop +15%.
                npf_drop = 1 - (1 - st.fouling) / (1 - st.f_clean)
                dp_rise = (1 + 1.6 * st.fouling) / (1 + 1.6 * st.f_clean) - 1
                other_cleaning = any(o.cip_left > 0 for o in self.states.values() if o is not st)
                if (npf_drop >= 0.10 or dp_rise >= 0.15) and not other_cleaning:  # never both trains at once
                    st.cip_left = CIP_HOURS
                    why = f"ירידת ספיקה {npf_drop*100:.1f}%" if npf_drop >= 0.10 else f"עליית הפרש לחצים {dp_rise*100:.1f}%"
                    self.con.execute(
                        "INSERT INTO events VALUES (?,?,?,?,?)",
                        (ts.isoformat(timespec="minutes"), st.name, "CIP", f"ניקוי CIP התחיל: {why} מאז הניקוי הקודם",
                         r.choice(OPERATORS)),
                    )

            doy = ts.timetuple().tm_yday
            feed_cond = 57600 + 500 * math.sin(2 * math.pi * (doy - 200) / 365) + r.gauss(0, 300)
            if status == "CIP":
                rows.append((ts.isoformat(timespec="minutes"), st.name, status, 0.0, 0.0, 2.0, 0.2,
                             round(feed_cond), 0.0, 0.0, round(temp, 2), round(turb, 2), 35.0, round(wave, 2), source,
                             round(0.3 + r.gauss(0, 0.03), 2), round(30 + 0.5 * temp + r.gauss(0, 0.3), 1)))
                continue

            f = st.fouling
            tc = tcf(temp)
            q_feed = DESIGN_FEED + r.gauss(0, 3)
            q_perm = DESIGN_PERM + r.gauss(0, 1.5)
            rec = q_perm / q_feed
            tds = 0.69 * feed_cond
            pi_feed = 0.000795 * tds * (273.15 + temp) / 298.15  # van 't Hoff
            osm = pi_feed * (-math.log(1 - rec) / rec) * CP_FACTOR  # log-mean + concentration polarization
            dp = 1.1 * (1.0 + 1.6 * f) + r.gauss(0, 0.03)
            ndp_need = NDP_REF / (tc * (1.0 - f))
            p_feed = osm + ndp_need + dp / 2.0 + r.gauss(0, 0.25)
            sp = 0.0045 * (1.0 + 0.8 * f) * (1.0 + 0.03 * (temp - 25.0))
            perm_cond = feed_cond * sp + r.gauss(0, 3)
            hyd = q_feed * p_feed / 36.0
            recovered = ERD_EFF * BOOSTER_EFF * (q_feed - q_perm) * (p_feed - dp) / 36.0
            power = (hyd - recovered) / (PUMP_EFF * st.pump_factor) + 0.30 * q_perm + r.gauss(0, 4)
            # pump health signals: a worn pump (pump_factor < 1) vibrates more and runs its bearings hotter
            wear = 1.0 - st.pump_factor
            vib = 2.0 + 35.0 * wear + r.gauss(0, 0.08)                     # mm/s RMS
            bearing = 58.0 + 0.4 * (temp - 20.0) + 120.0 * wear + r.gauss(0, 0.4)  # deg C
            rows.append((ts.isoformat(timespec="minutes"), st.name, status, round(q_feed, 1), round(q_perm, 1),
                         round(p_feed, 2), round(dp, 3), round(feed_cond), round(perm_cond, 1),
                         round(perm_cond + st.drift_us + r.gauss(0, 2), 1), round(temp, 2), round(turb, 2),
                         round(power, 1), round(wave, 2), source, round(vib, 2), round(bearing, 1)))
        if intake_event and 0 <= d - INTAKE_EVENT_DAY < 1 / 24:
            self.con.execute("INSERT INTO events VALUES (?,?,?,?,?)",
                             (ts.isoformat(timespec="minutes"), "*", "ALARM",
                              "עכירות גבוהה ביניקה (פריחת אצות?) - מסנני הטיפול המקדים בעומס", self.rng.choice(OPERATORS)))
        for hook in self.measure_hooks:
            rows = hook(rows, d)
        return rows

    def write(self, rows: list[tuple]) -> None:
        self.con.executemany("INSERT OR REPLACE INTO readings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)

    def run_until(self, end: datetime) -> int:
        n = 0
        while self.clock <= end:
            self.write(self.step(self.clock))
            self.clock += timedelta(hours=1)
            n += 1
        self._save_meta()
        self.con.commit()
        return n

    def tick(self) -> str:
        """Advance one simulated hour (live mode)."""
        rows = self.step(self.clock)
        self.write(rows)
        for cb in self.listeners:
            try:
                cb(rows)
            except Exception:
                pass
        ts = self.clock
        self.clock += timedelta(hours=1)
        self._save_meta()
        self.con.commit()
        return ts.isoformat(timespec="minutes")

    def _save_meta(self) -> None:
        for k, v in {"start": self.start.isoformat(timespec="minutes"), "clock": self.clock.isoformat(timespec="minutes"),
                     "sea_source": self.sea.source}.items():
            self.con.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (k, v))


def build_history(path: Path | None = None, days: int | None = None, offline: bool = False,
                  end: datetime | None = None, seed: int = 7, planted: bool = True,
                  measure_hooks: list | None = None) -> Simulator:
    """Create a fresh historian with `days` of hourly data ending at `end`.

    Without an explicit path, each start writes a new file and then points
    data/current_db.txt at it, so an MCP process reading the previous file is
    never disturbed (Windows cannot delete a file that is open)."""
    if path is None:
        path = config.DATA_DIR / f"historian-{int(_time.time())}.db"
        new_pointer = True
    else:
        new_pointer = False
    for suffix in ("", "-wal", "-shm"):
        p = path.with_name(path.name + suffix)
        if p.exists():
            p.unlink()
    con = connect(path)
    sea = Sea.load(offline=offline)
    days = days or config.HISTORY_DAYS
    end = hour_floor(end or datetime.now(ZoneInfo("Asia/Jerusalem")).replace(tzinfo=None)
                     - timedelta(days=config.LIVE_HEADROOM_DAYS))
    start = end - timedelta(days=days)
    sim = Simulator(con, sea, start, seed=seed, planted=planted, measure_hooks=measure_hooks)
    sim.run_until(end)
    if new_pointer:
        (config.DATA_DIR / "current_db.txt").write_text(path.name, encoding="utf-8")
        from . import historian
        historian.set_own(path)
        for old in config.DATA_DIR.glob("historian-*.db*"):  # tidy old runs nobody holds open
            if not old.name.startswith(path.name):
                try:
                    old.unlink()
                except OSError:
                    pass
    return sim
