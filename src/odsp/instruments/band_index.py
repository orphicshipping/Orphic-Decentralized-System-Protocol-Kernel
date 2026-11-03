# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned instrument geo.band_index@1.0.0.

FLAGGED subset of the pilot radiometry/earth-observation index idea. The full
raster stack and the GSC provider pin are not executed here. NDVI is
(nir - red) / (nir + red) per sample, and the mean is retained.
"""

from __future__ import annotations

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

INSTRUMENT_ID = "geo.band_index@1.0.0"


def ndvi(red: float, nir: float) -> float:
    total = nir + red
    if total == 0.0:
        raise ValueError("zero")
    return (nir - red) / total


def index_capture(job: dict[str, Any]) -> dict[str, Any]:
    if set(job) != {"instrument_id", "parameters", "capture", "input_digest"}:
        raise ValueError("job")
    if job["instrument_id"] != INSTRUMENT_ID or job["parameters"] != {"index": "ndvi"}:
        raise ValueError("parameters")
    capture = job["capture"]
    if capture.get("capture_type") != "geo.raster" or job["input_digest"] != digest_of(capture):
        raise ValueError("capture")
    values = [ndvi(red, nir) for red, nir in zip(capture["red"], capture["nir"])]
    return {
        "schema": "odsp.band_index_result.v1",
        "instrument_id": INSTRUMENT_ID,
        "needs_review": True,
        "index": "ndvi",
        "input_digest": job["input_digest"],
        "values": values,
        "mean": sum(values) / len(values),
    }


def main() -> int:
    try:
        job = __import__("json").loads(open("/app/job.json", encoding="utf-8").read())
        result = index_capture(job)
    except Exception:
        sys.stdout.write(__import__("json").dumps({"ok": False, "origin": "instrument", "detail": "invalid_job"}))
        return 1
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
