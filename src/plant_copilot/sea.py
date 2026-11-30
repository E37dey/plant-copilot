"""Real sea conditions off the Palmachim coast from the Open-Meteo marine API.

Sea-surface temperature drives membrane permeability (so feed pressure and
energy), and wave height drives intake turbidity (so fouling). These two
inputs are real public data. Everything inside the plant is simulated.

Open-Meteo's marine values are model data (reanalysis and forecast), not a
buoy measurement. If the API cannot be reached, a seasonal curve is used and
every row is labelled ``synthetic`` so the dashboard can say so.
"""

from __future__ import annotations

import json
import math
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from . import config

API = (
    "https://marine-api.open-meteo.com/v1/marine?latitude={lat}&longitude={lon}"
    "&hourly=sea_surface_temperature,wave_height&past_days={past}&forecast_days=7"
    "&timezone=Asia%2FJerusalem"
)


class Sea:
    """Hourly sea temperature (C) and wave height (m), keyed by local hour."""

    def __init__(self, series: dict[str, tuple[float, float]], source: str):
        self.series = series
        self.source = source

    @classmethod
    def load(cls, cache: Path | None = None, past_days: int = 92, offline: bool = False) -> "Sea":
        cache = cache or (config.DATA_DIR / "sea_cache.json")
        if not offline:
            try:
                url = API.format(lat=config.LATITUDE, lon=config.LONGITUDE, past=min(past_days, 92))
                with urllib.request.urlopen(url, timeout=15) as r:
                    raw = json.load(r)
                h = raw["hourly"]
                series = {}
                for t, sst, wave in zip(h["time"], h["sea_surface_temperature"], h["wave_height"]):
                    if sst is not None and wave is not None:
                        series[t[:13]] = (float(sst), float(wave))
                if len(series) > 24:
                    cache.parent.mkdir(parents=True, exist_ok=True)
                    cache.write_text(json.dumps(series), encoding="utf-8")
                    return cls(series, "open-meteo")
            except Exception:
                pass
        if cache.exists():
            try:
                return cls({k: tuple(v) for k, v in json.loads(cache.read_text(encoding="utf-8")).items()}, "open-meteo-cache")
            except Exception:
                pass
        return cls({}, "synthetic")

    def at(self, ts: datetime) -> tuple[float, float, str]:
        key = ts.strftime("%Y-%m-%dT%H")
        if key in self.series:
            t, w = self.series[key]
            return t, w, self.source
        # Seasonal fallback for hours the API does not cover.
        doy = ts.timetuple().tm_yday
        temp = 23.0 + 5.0 * math.sin(2 * math.pi * (doy - 120) / 365.0)
        wave = 0.7 + 0.5 * max(0.0, math.sin(2 * math.pi * doy / 9.0))
        return temp, wave, "synthetic"

    def coverage(self) -> tuple[str | None, str | None]:
        keys = sorted(self.series)
        return (keys[0], keys[-1]) if keys else (None, None)


def hour_floor(dt: datetime) -> datetime:
    return dt.replace(minute=0, second=0, microsecond=0)


def last_real_hour(sea: Sea) -> datetime | None:
    first, last = sea.coverage()
    return datetime.strptime(last, "%Y-%m-%dT%H") if last else None


__all__ = ["Sea", "hour_floor", "last_real_hour", "timedelta"]
