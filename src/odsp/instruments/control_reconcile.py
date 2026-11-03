# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned instrument geo.control_reconcile@1.0.0.

FLAGGED pin. Horizontal residual r and covariance C = C_survey + C_control
give chi-square r^T C^{-1} r with 2 degrees of freedom. The critical value is
chi_square critical_value(0.05, 2), the closed form in the pilot at
src/ciw/fluid_experiment_statistics.py:30-57 (SHA 34361b98). That value rounds
to the NIST/SEMATECH e-Handbook 1.3.6.7.4 table entry 5.991. The result stays
held for an operator: reconciled coordinates are null until review.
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

INSTRUMENT_ID = "geo.control_reconcile@1.0.0"


def chi_square_survival(x: float, df: int) -> float:
    """Regularized upper incomplete gamma for a positive integer df.

    Adapted from the pilot src/ciw/fluid_experiment_statistics.py:30-44.
    The Mahalanobis driver in that file is not used.
    """
    if x <= 0:
        return 1.0
    z = x / 2.0
    if df % 2 == 0:
        logs = [-z + j * math.log(z) - math.lgamma(j + 1) for j in range(df // 2)]
        largest = max(logs)
        answer = math.exp(largest) * sum(math.exp(item - largest) for item in logs)
    else:
        answer = math.erfc(math.sqrt(z))
        for j in range((df - 1) // 2):
            s = 0.5 + j
            answer += math.exp(s * math.log(z) - z - math.lgamma(s + 1))
    return max(0.0, min(1.0, answer))


def critical_value(alpha: float, df: int) -> float:
    """Bisection critical value. Pilot src/ciw/fluid_experiment_statistics.py:47-57."""
    lower, upper = 0.0, float(df)
    while chi_square_survival(upper, df) > alpha:
        upper *= 2.0
    for _ in range(80):
        middle = (lower + upper) / 2.0
        if chi_square_survival(middle, df) > alpha:
            lower = middle
        else:
            upper = middle
    return (lower + upper) / 2.0


CHI_SQUARE_95_DF2 = critical_value(0.05, 2)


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
        "critical_value_source": "pilot fluid_experiment_statistics.critical_value(0.05, 2); NIST/SEMATECH 1.3.6.7.4 rounds it to 5.991",
        "reconciliation": {
            "status": "held",
            "reasons": ["operator_review_required"],
            "scope": "declared_geometric_policy_only",
            "reconciled_points_m": None,
        },
        "crs": "EPSG:3857",
        "survey_digest": job["survey_digest"],
        "control_digest": job["control_digest"],
        "points": rows,
        "aggregate_chi_square": sum(row["chi_square"] for row in rows),
        "aggregate_degrees_of_freedom": 2 * len(rows),
        "aggregate_critical": critical_value(0.05, 2 * len(rows)) if rows else CHI_SQUARE_95_DF2,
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
