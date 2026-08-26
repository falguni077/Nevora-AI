"""
Weather Agent tools: cloud-cover lookup for imaging targets.

Calls Open-Meteo (free, no API key) for real forecast data. Falls back to a
deterministic pseudo-random mock if the network call fails, so the demo
never stalls on an external outage.
"""
from __future__ import annotations
import random

import httpx

from config import settings


def get_cloud_cover(target_lat: float, target_lon: float, hours_ahead: int = 6) -> dict:
    """Returns forecast cloud cover percentage for a target location.

    Args:
        target_lat: Latitude in degrees.
        target_lon: Longitude in degrees.
        hours_ahead: Hours into the future to check.
    """
    try:
        resp = httpx.get(
            settings.WEATHER_API_BASE,
            params={
                "latitude": target_lat,
                "longitude": target_lon,
                "hourly": "cloudcover",
                "forecast_days": 1,
            },
            timeout=5.0,
        )
        resp.raise_for_status()
        data = resp.json()
        clouds = data["hourly"]["cloudcover"]
        idx = min(hours_ahead, len(clouds) - 1)
        cloud_pct = clouds[idx]
        source = "open-meteo"
    except Exception:
        # Deterministic mock so behavior is reproducible in offline demos.
        seed = int(abs(target_lat * 1000) + abs(target_lon * 1000)) + hours_ahead
        cloud_pct = random.Random(seed).randint(0, 100)
        source = "mock"

    return {
        "target_lat": target_lat,
        "target_lon": target_lon,
        "hours_ahead": hours_ahead,
        "cloud_cover_pct": cloud_pct,
        "imaging_viable": cloud_pct < 40,
        "source": source,
    }
