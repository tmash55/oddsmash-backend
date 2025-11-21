#!/usr/bin/env python3
"""Shared helpers for MLB venue discovery and backfill."""

from __future__ import annotations

from collections import Counter
from typing import Any

import requests

VENUES_URL = "https://statsapi.mlb.com/api/v1/venues"
DEFAULT_HYDRATE = "location,fieldInfo,timezone"


def _as_int(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fetch_venues(hydrate: str = DEFAULT_HYDRATE, timeout: int = 60) -> list[dict[str, Any]]:
    params = {"hydrate": hydrate}
    response = requests.get(VENUES_URL, params=params, timeout=timeout)
    response.raise_for_status()
    payload = response.json()
    venues = payload.get("venues", [])
    if not isinstance(venues, list):
        raise RuntimeError("Unexpected MLB venues payload shape")
    return venues


def flatten_venue(venue: dict[str, Any]) -> dict[str, Any]:
    location = venue.get("location") or {}
    coords = location.get("defaultCoordinates") or {}
    timezone = venue.get("timeZone") or {}
    field_info = venue.get("fieldInfo") or {}

    return {
        "venue_id": _as_int(venue.get("id")),
        "name": venue.get("name"),
        "source_link": venue.get("link"),
        "active": venue.get("active"),
        "season": _as_int(venue.get("season")),
        "address1": location.get("address1"),
        "address2": location.get("address2"),
        "city": location.get("city"),
        "state": location.get("state"),
        "state_abbrev": location.get("stateAbbrev"),
        "postal_code": location.get("postalCode"),
        "country": location.get("country"),
        "latitude": _as_float(coords.get("latitude")),
        "longitude": _as_float(coords.get("longitude")),
        "azimuth_angle": _as_float(location.get("azimuthAngle")),
        "elevation": _as_int(location.get("elevation")),
        "phone": location.get("phone"),
        "timezone_id": timezone.get("id"),
        "timezone_abbr": timezone.get("tz"),
        "timezone_offset": _as_int(timezone.get("offset")),
        "timezone_offset_game_time": _as_int(timezone.get("offsetAtGameTime")),
        "capacity": _as_int(field_info.get("capacity")),
        "turf_type": field_info.get("turfType"),
        "roof_type": field_info.get("roofType"),
        "left_line": _as_int(field_info.get("leftLine")),
        "left_field": _as_int(field_info.get("left")),
        "left_center": _as_int(field_info.get("leftCenter")),
        "center_field": _as_int(field_info.get("center")),
        "right_center": _as_int(field_info.get("rightCenter")),
        "right_field": _as_int(field_info.get("right")),
        "right_line": _as_int(field_info.get("rightLine")),
    }


def flatten_venues(venues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = [flatten_venue(venue) for venue in venues]
    return [row for row in rows if row.get("venue_id") is not None]


def collect_field_inventory(venues: list[dict[str, Any]]) -> tuple[Counter[str], dict[str, set[str]]]:
    counts: Counter[str] = Counter()
    types: dict[str, set[str]] = {}

    def walk(value: Any, prefix: str = "") -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                path = f"{prefix}.{key}" if prefix else key
                counts[path] += 1
                types.setdefault(path, set()).add(type(item).__name__)
                walk(item, path)

    for venue in venues:
        walk(venue)
    return counts, types
