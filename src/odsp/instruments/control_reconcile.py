# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned instrument geo.control_reconcile@1.0.0.

FLAGGED pin. The pilot was not readable, so there is no pilot test vector.
Horizontal residual r and covariance C = C_survey + C_control give
chi-square r^T C^{-1} r with 2 degrees of freedom. The 0.95 critical value
5.991 is the NIST/SEMATECH e-Handbook table for nu=2. The result is a held
projection: needs_review is true whether or not the residual is consistent.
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

INSTRUMENT_ID = "geo.control_reconcile@1.0.0"
# NIST/SEMATECH e-Handbook of Statistical Methods, section 1.3.6.7.4,
# upper-tail critical values, nu = 2, probability less than the critical value 0.95.
CHI_SQUARE_95_DF2 = 5.991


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


def reconcile(job: dict[str, Any]) -> dict[str, Any]:
    if set(job) != {"instrument_id", "parameters", "survey", "control", "survey_digest", "control_digest"}:
        raise ValueError("job")
    if job["instrument_id"] != INSTRUMENT_ID:
        raise ValueError("instrument")
    parameters = job["parameters"]
    if not isinstance(parameters, dict) or parameters != {"confidence": "0.95"}:
        raise ValueError("parameters")
    survey = job["survey"]
    control = job["control"]
    if survey.get("capture_type") != "geo.gnss_rtk" or control.get("capture_type") != "geo.gnss_rtk":
        raise ValueError("capture")
    if survey.get("crs") != control.get("crs") or survey.get("crs") != "EPSG:3857":
        raise ValueError("crs")
    if job["survey_digest"] != digest_of(survey) or job["control_digest"] != digest_of(control):
        raise ValueError("digest")
    control_by_id = {point["point_id"]: point for point in control["points"]}
    if set(control_by_id) != {point["point_id"] for point in survey["points"]}:
        raise ValueError("points")
    rows = []
    for point in survey["points"]:
        other = control_by_id[point["point_id"]]
        residual = [point["coordinates"][i] - other["coordinates"][i] for i in range(3)]
        combined = []
        for i in range(2):
            combined.append(
                [
                    point["covariance_enu_m2"][i][j] + other["covariance_enu_m2"][i][j]
                    for j in range(2)
                ]
            )
        chi_square = _quad(residual[:2], _invert2(combined))
        rows.append(
            {
                "point_id": point["point_id"],
                "residual_m": residual,
                "chi_square": chi_square,
                "degrees_of_freedom": 2,
                "consistent": chi_square <= CHI_SQUARE_95_DF2,
            }
        )
    return {
        "schema": "odsp.reconcile_result.v1",
        "instrument_id": INSTRUMENT_ID,
        "needs_review": True,
        "confidence": "0.95",
        "critical_value": CHI_SQUARE_95_DF2,
        "critical_value_source": "NIST/SEMATECH e-Handbook 1.3.6.7.4 nu=2 p=0.95",
        "crs": "EPSG:3857",
        "survey_digest": job["survey_digest"],
        "control_digest": job["control_digest"],
        "points": rows,
    }


def main() -> int:
    try:
        job = __import__("json").loads(open("/app/job.json", encoding="utf-8").read())
        result = reconcile(job)
    except Exception:
        sys.stdout.write(
            __import__("json").dumps({"ok": False, "origin": "instrument", "detail": "invalid_job"})
        )
        return 1
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
