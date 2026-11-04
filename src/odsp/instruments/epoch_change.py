# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned instrument geo.epoch_change@1.0.0.

FLAGGED. The pilot has no GNSS/RTK or epoch-change module. This compares two
retained geo.gnss_rtk captures of the same point ids and CRS. The statistic is
the horizontal chi-square used by geo.control_reconcile. needs_review stays true.
"""

from __future__ import annotations

import math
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

INSTRUMENT_ID = "geo.epoch_change@1.0.0"


def _critical(alpha: float, df: int) -> float:
    def survival(x: float, degrees: int) -> float:
        if x <= 0:
            return 1.0
        z = x / 2.0
        if degrees % 2 == 0:
            logs = [-z + j * math.log(z) - math.lgamma(j + 1) for j in range(degrees // 2)]
            largest = max(logs)
            return max(0.0, min(1.0, math.exp(largest) * sum(math.exp(item - largest) for item in logs)))
        answer = math.erfc(math.sqrt(z))
        for j in range((degrees - 1) // 2):
            s = 0.5 + j
            answer += math.exp(s * math.log(z) - z - math.lgamma(s + 1))
        return max(0.0, min(1.0, answer))

    lower, upper = 0.0, float(df)
    while survival(upper, df) > alpha:
        upper *= 2.0
    for _ in range(80):
        middle = (lower + upper) / 2.0
        if survival(middle, df) > alpha:
            lower = middle
        else:
            upper = middle
    return (lower + upper) / 2.0


def _invert2(matrix: list[list[float]]) -> list[list[float]]:
    a, b = matrix[0][0], matrix[0][1]
    c, d = matrix[1][0], matrix[1][1]
    det = a * d - b * c
    if det <= 0.0:
        raise ValueError("singular")
    return [[d / det, -b / det], [-c / det, a / det]]


def _quad(residual: list[float], inverse: list[list[float]]) -> float:
    transformed = [
        inverse[0][0] * residual[0] + inverse[0][1] * residual[1],
        inverse[1][0] * residual[0] + inverse[1][1] * residual[1],
    ]
    return residual[0] * transformed[0] + residual[1] * transformed[1]


def detect(job: dict[str, Any]) -> dict[str, Any]:
    if set(job) != {"instrument_id", "parameters", "before", "after", "before_digest", "after_digest"}:
        raise ValueError("job")
    if job["instrument_id"] != INSTRUMENT_ID or job["parameters"] != {"confidence": "0.95"}:
        raise ValueError("parameters")
    before, after = job["before"], job["after"]
    if before.get("crs") != after.get("crs") or before.get("capture_type") != "geo.gnss_rtk":
        raise ValueError("crs")
    if job["before_digest"] != digest_of(before) or job["after_digest"] != digest_of(after):
        raise ValueError("digest")
    later = {point["point_id"]: point for point in after["points"]}
    if set(later) != {point["point_id"] for point in before["points"]}:
        raise ValueError("points")
    point_critical = _critical(0.05, 2)
    rows = []
    for point in before["points"]:
        other = later[point["point_id"]]
        residual = [other["coordinates"][i] - point["coordinates"][i] for i in range(3)]
        combined = [
            [point["covariance_enu_m2"][i][j] + other["covariance_enu_m2"][i][j] for j in range(2)]
            for i in range(2)
        ]
        chi_square = _quad(residual[:2], _invert2(combined))
        rows.append(
            {
                "point_id": point["point_id"],
                "displacement_m": residual,
                "chi_square": chi_square,
                "significant": chi_square > point_critical,
            }
        )
    return {
        "schema": "odsp.epoch_change_result.v1",
        "instrument_id": INSTRUMENT_ID,
        "needs_review": True,
        "crs": before["crs"],
        "before_digest": job["before_digest"],
        "after_digest": job["after_digest"],
        "aggregate_chi_square": sum(row["chi_square"] for row in rows),
        "aggregate_critical": _critical(0.05, 2 * len(rows)),
        "points": rows,
    }


def main() -> int:
    try:
        job = __import__("json").loads(open("/app/job.json", encoding="utf-8").read())
        result = detect(job)
    except Exception:
        sys.stdout.write(__import__("json").dumps({"ok": False, "origin": "instrument", "detail": "invalid_job"}))
        return 1
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
