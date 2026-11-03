# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned example geo.scene_control@1.0.0.

FLAGGED. Binds one retained raster and one retained GNSS capture. It does not
fuse them and it does not actuate. The result stays held.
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

INSTRUMENT_ID = "geo.scene_control@1.0.0"


def bind(job: dict[str, Any]) -> dict[str, Any]:
    if job.get("instrument_id") != INSTRUMENT_ID or job.get("parameters") != {"bind": "retained"}:
        raise ValueError("parameters")
    raster, gnss = job["raster"], job["gnss"]
    if raster.get("capture_type") != "geo.raster" or gnss.get("capture_type") != "geo.gnss_rtk":
        raise ValueError("types")
    if job["raster_digest"] != digest_of(raster) or job["gnss_digest"] != digest_of(gnss):
        raise ValueError("digest")
    return {
        "schema": "odsp.scene_control_result.v1",
        "instrument_id": INSTRUMENT_ID,
        "needs_review": True,
        "raster_digest": job["raster_digest"],
        "gnss_digest": job["gnss_digest"],
        "fused": False,
        "actuation": "not_permitted",
    }


def main() -> int:
    try:
        job = __import__("json").loads(open("/app/job.json", encoding="utf-8").read())
        result = bind(job)
    except Exception:
        sys.stdout.write(__import__("json").dumps({"ok": False, "origin": "instrument", "detail": "invalid_job"}))
        return 1
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
