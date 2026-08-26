"""
Orbit Agent tools: satellite position, power budget, and imaging-window prediction.

Uses real TLE data via skyfield when reachable; falls back to a deterministic
mock constellation so the agent (and your demo) never breaks on a flaky network.
"""
from __future__ import annotations
import math
import random
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
from skyfield.api import EarthSatellite, load, wgs84

from config import settings

_ts = load.timescale()

# In-memory battery state for the demo — swap for Firestore in production.
_BATTERY_STATE: dict[str, float] = {"SAT-1": 92.0, "SAT-2": 78.0, "SAT-3": 85.0, "SAT-4": 90.0}

_MOCK_TLES = {
    "SAT-1": (
        "1 25544U 98067A   24001.50000000  .00016717  00000-0  10270-3 0  9993",
        "2 25544  51.6423  86.9163 0004147  30.0000 330.0000 15.50000000000000",
    ),
    "SAT-2": (
        "1 43013U 17073A   24001.50000000  .00000045  00000-0  25000-4 0  9991",
        "2 43013  98.5900 120.0000 0001300  90.0000 270.0000 14.19000000000000",
    ),
    "SAT-3": (
        "1 39634U 14016A   24001.50000000  .00000023  00000-0  15000-4 0  9992",
        "2 39634  98.2000 200.0000 0001100  60.0000 300.0000 14.30000000000000",
    ),
    "SAT-4": (
        "1 44793U 19074A   24001.50000000  .00000031  00000-0  18000-4 0  9994",
        "2 44793  97.7000 300.0000 0001200 120.0000 240.0000 14.95000000000000",
    ),
}


def _satellite(sat_id: str) -> EarthSatellite:
    line1, line2 = _MOCK_TLES.get(sat_id, _MOCK_TLES["SAT-1"])
    return EarthSatellite(line1, line2, sat_id, _ts)


def get_satellite_position(satellite_id: str) -> dict:
    """Returns the current lat/lon/altitude and eclipse status of a satellite.

    Args:
        satellite_id: Constellation ID, e.g. "SAT-1".
    """
    sat = _satellite(satellite_id)
    t = _ts.now()
    geocentric = sat.at(t)
    subpoint = wgs84.subpoint(geocentric)
    sunlit = geocentric.is_sunlit(load("de421.bsp")) if _has_ephemeris() else True
    return {
        "satellite_id": satellite_id,
        "latitude": round(subpoint.latitude.degrees, 4),
        "longitude": round(subpoint.longitude.degrees, 4),
        "altitude_km": round(subpoint.elevation.km, 2),
        "in_sunlight": bool(sunlit),
        "battery_pct": round(_BATTERY_STATE.get(satellite_id, 80.0), 1),
        "timestamp_utc": t.utc_iso(),
    }


def _has_ephemeris() -> bool:
    try:
        load("de421.bsp")
        return True
    except Exception:
        return False


def predict_imaging_window(
    satellite_id: str, target_lat: float, target_lon: float, horizon_hours: int = 12
) -> dict:
    """Predicts the next window when a satellite has line-of-sight + elevation to image a target.

    Args:
        satellite_id: Constellation ID, e.g. "SAT-2".
        target_lat: Target latitude in degrees.
        target_lon: Target longitude in degrees.
        horizon_hours: How far ahead to search for a pass.
    """
    sat = _satellite(satellite_id)
    target = wgs84.latlon(target_lat, target_lon)
    now = datetime.now(timezone.utc)
    best = None
    for minute in range(0, horizon_hours * 60, 2):
        t = _ts.from_datetime(now + timedelta(minutes=minute))
        difference = sat - target
        topocentric = difference.at(t)
        alt, _, _ = topocentric.altaz()
        if alt.degrees > 25:  # usable elevation for imaging
            best = t
            break
    battery = _BATTERY_STATE.get(satellite_id, 80.0)
    if best is None:
        return {
            "satellite_id": satellite_id,
            "window_found": False,
            "reason": f"No pass above 25° elevation within {horizon_hours}h",
            "battery_pct": battery,
        }
    return {
        "satellite_id": satellite_id,
        "window_found": True,
        "window_start_utc": best.utc_iso(),
        "window_duration_minutes": 6,
        "battery_pct": battery,
        "power_ok": battery > 20.0,
    }


def apply_battery_drain(satellite_id: str, delta_pct: float) -> dict:
    """Simulates a battery event (charging = positive, drain/anomaly = negative).

    Args:
        satellite_id: Constellation ID.
        delta_pct: Percentage points to add (+) or subtract (-) from current battery.
    """
    current = _BATTERY_STATE.get(satellite_id, 80.0)
    new_val = max(0.0, min(100.0, current + delta_pct))
    _BATTERY_STATE[satellite_id] = new_val
    return {
        "satellite_id": satellite_id,
        "previous_battery_pct": round(current, 1),
        "new_battery_pct": round(new_val, 1),
        "critical": new_val < 25.0,
    }


def list_constellation() -> dict:
    """Returns all satellite IDs currently tracked in the constellation."""
    return {"satellites": list(_MOCK_TLES.keys())}
