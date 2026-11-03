# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned instrument geo.cloud_qa@1.0.0.

FLAGGED. The pilot has no LiDAR module. Bounds and count come from a retained
point list. PLY reading is a separate ASCII reader used before retention, so
the model never supplies a path.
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

INSTRUMENT_ID = "geo.cloud_qa@1.0.0"


def summarize(job: dict[str, Any]) -> dict[str, Any]:
    if set(job) != {"instrument_id", "parameters", "capture", "input_digest"}:
        raise ValueError("job")
    if job["instrument_id"] != INSTRUMENT_ID or job["parameters"] != {"qa": "bounds"}:
        raise ValueError("parameters")
    capture = job["capture"]
    if capture.get("capture_type") != "geo.point_cloud" or job["input_digest"] != digest_of(capture):
        raise ValueError("capture")
    points = capture["points"]
    count = len(points)
    lows = [min(point[axis] for point in points) for axis in range(3)]
    highs = [max(point[axis] for point in points) for axis in range(3)]
    span = [highs[axis] - lows[axis] for axis in range(3)]
    volume = span[0] * span[1] * span[2]
    return {
        "schema": "odsp.cloud_qa_result.v1",
        "instrument_id": INSTRUMENT_ID,
        "needs_review": True,
        "input_digest": job["input_digest"],
        "count": count,
        "min_m": lows,
        "max_m": highs,
        "density_per_m3": None if volume == 0.0 else count / volume,
    }


def main() -> int:
    try:
        job = __import__("json").loads(open("/app/job.json", encoding="utf-8").read())
        result = summarize(job)
    except Exception:
        sys.stdout.write(__import__("json").dumps({"ok": False, "origin": "instrument", "detail": "invalid_job"}))
        return 1
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
