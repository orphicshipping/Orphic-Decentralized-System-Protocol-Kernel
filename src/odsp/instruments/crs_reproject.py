# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned instrument geo.crs_reproject@1.0.0.

FLAGGED pin. The pilot repository was not readable, so this is not a pilot
instrument. Coordinates are produced by pinned pyproj/PROJ with PROJ_NETWORK
off and no grid step. Horizontal covariance uses the spherical Web Mercator
scale published with PROJ's webmerc definition: k = sec(latitude).

Allowed transform: EPSG:4326 to EPSG:3857 only.
"""

from __future__ import annotations

import math
import os
import sys
from typing import Any

try:
    from odsp.canonical import canonical_bytes, digest_of
except ImportError:
    import importlib.util

    _spec = importlib.util.spec_from_file_location("canonical", "/app/canonical.py")
    if _spec is None or _spec.loader is None:
        raise
    _canonical = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_canonical)
    canonical_bytes = _canonical.canonical_bytes
    digest_of = _canonical.digest_of

INSTRUMENT_ID = "geo.crs_reproject@1.0.0"
SOURCE_CRS = "EPSG:4326"
TARGET_CRS = "EPSG:3857"
# WGS84 sphere radius used by +proj=webmerc +ellps=WGS84. PROJ documentation,
# Web Mercator / Pseudo Mercator, mathematical definition and the worked example.
WGS84_A_M = 6378137.0


def _fail(detail: str) -> int:
    sys.stdout.write(
        __import__("json").dumps({"ok": False, "origin": "instrument", "detail": detail})
    )
    return 1


def _scale(latitude_deg: float) -> float:
    phi = math.radians(latitude_deg)
    cosine = math.cos(phi)
    if cosine <= 1e-12:
        raise ValueError("latitude")
    return 1.0 / cosine


def _propagate(point: dict[str, Any], easting: float, northing: float) -> dict[str, Any]:
    lon_deg, lat_deg, height = point["coordinates"]
    scale = _scale(lat_deg)
    covariance = point["covariance_enu_m2"]
    # J = diag(k, k, 1) from local east/north/up metres into Web Mercator metres.
    # k = sec(phi) follows dEasting/dEast = a * d(lambda)/dEast = sec(phi).
    propagated = []
    for i in range(3):
        row = []
        si = scale if i < 2 else 1.0
        for j in range(3):
            sj = scale if j < 2 else 1.0
            row.append(si * covariance[i][j] * sj)
        propagated.append(row)
    return {
        "point_id": point["point_id"],
        "fix": point["fix"],
        "easting_m": easting,
        "northing_m": northing,
        "height_m": height,
        "covariance_enu_m2": propagated,
    }


def reproject(job: dict[str, Any]) -> dict[str, Any]:
    os.environ["PROJ_NETWORK"] = "OFF"
    prefix = os.environ.get("ODSP_PYPROJ_PREFIX")
    if prefix:
        import sys
        if prefix not in sys.path:
            sys.path.insert(0, prefix)
    if set(job) != {"instrument_id", "parameters", "capture", "input_digest"}:
        raise ValueError("job")
    if job["instrument_id"] != INSTRUMENT_ID:
        raise ValueError("instrument")
    parameters = job["parameters"]
    if not isinstance(parameters, dict) or set(parameters) != {"target_crs"}:
        raise ValueError("parameters")
    if parameters["target_crs"] != TARGET_CRS:
        raise ValueError("target")
    capture = job["capture"]
    if capture.get("crs") != SOURCE_CRS or capture.get("capture_type") != "geo.gnss_rtk":
        raise ValueError("capture")
    if job["input_digest"] != digest_of(capture):
        raise ValueError("digest")
    from pyproj import Transformer

    transformer = Transformer.from_crs(SOURCE_CRS, TARGET_CRS, always_xy=True)
    definition = transformer.to_proj4()
    if "grid" in definition or "hgridshift" in definition or "vgridshift" in definition:
        raise RuntimeError("grid_required")
    points = []
    for point in capture["points"]:
        lon_deg, lat_deg, _height = point["coordinates"]
        easting, northing = transformer.transform(lon_deg, lat_deg)
        points.append(_propagate(point, float(easting), float(northing)))
    return {
        "schema": "odsp.reproject_result.v1",
        "instrument_id": INSTRUMENT_ID,
        "source_crs": SOURCE_CRS,
        "target_crs": TARGET_CRS,
        "pyproj_version": __import__("pyproj").__version__,
        "proj_version": __import__("pyproj").__proj_version__,
        "proj_network": "OFF",
        "input_digest": job["input_digest"],
        "points": points,
    }


def main() -> int:
    try:
        job = __import__("json").loads(open("/app/job.json", encoding="utf-8").read())
        result = reproject(job)
    except RuntimeError as exc:
        if str(exc) == "grid_required":
            return _fail("grid_required")
        return _fail("invalid_job")
    except Exception:
        return _fail("invalid_job")
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
