# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""WGS84 geodetic to local ENU.

Adapted from the pilot src/net_geomatics/gis.py (HEAD 34361b98): WGS84_A_M,
WGS84_F, _ecef and coordinates_enu. NumPy is not used. The pilot function does
not propagate covariance, and this module does not add that.

The PROJ pipeline string is the pilot src/ciw/spatial_records.py pipeline().
"""

from __future__ import annotations

import math
from typing import Any

WGS84_A_M = 6378137.0
WGS84_F = 1.0 / 298.257223563


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("coordinate is not a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("coordinate is not finite")
    return number


def _geodetic(value: dict[str, Any]) -> tuple[float, float, float]:
    if set(value) != {"longitude_deg", "latitude_deg", "ellipsoid_height_m"}:
        raise ValueError("geodetic keys")
    lon = _number(value["longitude_deg"])
    lat = _number(value["latitude_deg"])
    height = _number(value["ellipsoid_height_m"])
    if not -180.0 <= lon <= 180.0 or not -90.0 <= lat <= 90.0:
        raise ValueError("Longitude must be [-180,180] and latitude [-90,90] degrees")
    if abs(height) > 1e7:
        raise ValueError("Ellipsoid height exceeds this reference's +/-10,000 km bound")
    return math.radians(lon), math.radians(lat), height


def _ecef(lon: float, lat: float, height: float) -> tuple[float, float, float]:
    e2 = WGS84_F * (2.0 - WGS84_F)
    n = WGS84_A_M / math.sqrt(1.0 - e2 * math.sin(lat) ** 2)
    return (
        (n + height) * math.cos(lat) * math.cos(lon),
        (n + height) * math.cos(lat) * math.sin(lon),
        (n * (1.0 - e2) + height) * math.sin(lat),
    )


def _dot(row: tuple[float, float, float], column: tuple[float, float, float]) -> float:
    return row[0] * column[0] + row[1] * column[1] + row[2] * column[2]


def coordinates_enu(origin: dict[str, Any], points: list[dict[str, Any]]) -> dict[str, Any]:
    """Origin-fixed local ENU. Order is east, north, up, in metres."""
    if not isinstance(points, list) or not 1 <= len(points) <= 4096:
        raise ValueError("Require between 1 and 4096 point objects")
    origin_llh = _geodetic(origin)
    locations = [_geodetic(point) for point in points]
    lon, lat, _height = origin_llh
    rotation = (
        (-math.sin(lon), math.cos(lon), 0.0),
        (-math.sin(lat) * math.cos(lon), -math.sin(lat) * math.sin(lon), math.cos(lat)),
        (math.cos(lat) * math.cos(lon), math.cos(lat) * math.sin(lon), math.sin(lat)),
    )
    origin_ecef = _ecef(*origin_llh)
    converted = []
    for location in locations:
        position = _ecef(*location)
        delta = tuple(position[i] - origin_ecef[i] for i in range(3))
        converted.append(
            {
                "ecef_m": list(position),
                "enu_m": [_dot(row, delta) for row in rotation],
            }
        )
    return {
        "datum": "WGS84 ellipsoid",
        "origin_ecef_m": list(origin_ecef),
        "points": converted,
    }


def local_frame_pipeline(origin: tuple[float, float, float]) -> str:
    """Pilot spatial_records.pipeline: unitconvert, cart(WGS84), topocentric."""
    lon, lat, height = (float(item) for item in origin)
    return (
        "+proj=pipeline +step +proj=unitconvert +xy_in=deg +xy_out=rad "
        "+step +proj=cart +ellps=WGS84 +step +proj=topocentric +ellps=WGS84 "
        f"+lon_0={lon!r} +lat_0={lat!r} +h_0={height!r}"
    )
