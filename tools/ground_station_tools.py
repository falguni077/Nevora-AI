"""
Ground Station Agent tools: downlink window availability and receiver load.
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone

GROUND_STATIONS = {
    "GS-DEHRADUN": {"lat": 30.3165, "lon": 78.0322, "max_concurrent": 2},
    "GS-SVALBARD": {"lat": 78.2232, "lon": 15.6267, "max_concurrent": 3},
    "GS-PERTH": {"lat": -31.9505, "lon": 115.8605, "max_concurrent": 2},
}

# demo state: station_id -> list of busy slot counts
_ACTIVE_DOWNLINKS: dict[str, int] = {gs: 0 for gs in GROUND_STATIONS}


def list_ground_stations() -> dict:
    """Returns all available ground stations and their capacity."""
    return {
        "stations": [
            {"id": gs_id, **info, "active_downlinks": _ACTIVE_DOWNLINKS[gs_id]}
            for gs_id, info in GROUND_STATIONS.items()
        ]
    }


def check_downlink_availability(ground_station_id: str) -> dict:
    """Checks whether a ground station has free downlink capacity right now.

    Args:
        ground_station_id: e.g. "GS-DEHRADUN".
    """
    info = GROUND_STATIONS.get(ground_station_id)
    if not info:
        return {"error": f"Unknown ground station {ground_station_id}"}
    active = _ACTIVE_DOWNLINKS[ground_station_id]
    return {
        "ground_station_id": ground_station_id,
        "capacity": info["max_concurrent"],
        "active_downlinks": active,
        "available": active < info["max_concurrent"],
    }


def reserve_downlink(ground_station_id: str, satellite_id: str) -> dict:
    """Reserves a downlink slot at a ground station for a satellite pass.

    Args:
        ground_station_id: e.g. "GS-PERTH".
        satellite_id: e.g. "SAT-1".
    """
    info = GROUND_STATIONS.get(ground_station_id)
    if not info:
        return {"error": f"Unknown ground station {ground_station_id}"}
    if _ACTIVE_DOWNLINKS[ground_station_id] >= info["max_concurrent"]:
        return {"reserved": False, "reason": "Station at capacity"}
    _ACTIVE_DOWNLINKS[ground_station_id] += 1
    window_start = datetime.now(timezone.utc) + timedelta(minutes=5)
    return {
        "reserved": True,
        "ground_station_id": ground_station_id,
        "satellite_id": satellite_id,
        "window_start_utc": window_start.isoformat(),
        "window_duration_minutes": 8,
    }
