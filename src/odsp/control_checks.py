# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Numeric comparison of retained series.

Adapted from the pilot src/ciw/control_checks.py `compare`. The right series is
the reference. There is no interpolation and no imputation. Agreement is not
formal verification.
"""

from __future__ import annotations

from typing import Any


def compare_series(left: list[dict[str, Any]], right: list[dict[str, Any]], *, atol: float, rtol: float = 0.0) -> dict[str, Any]:
    if [row.get("t") for row in left] != [row.get("t") for row in right]:
        return {"status": "INDETERMINATE", "reason": "timestamp_grid", "claim_scope": "numerical_not_verification"}
    errors = []
    for observed, reference in zip(left, right):
        if observed.get("v") is None or reference.get("v") is None:
            return {"status": "INDETERMINATE", "reason": "missing_value", "claim_scope": "numerical_not_verification"}
        errors.append(abs(float(observed["v"]) - float(reference["v"])))
    limits = [atol + rtol * abs(float(row["v"])) for row in right]
    passed = all(error <= limit for error, limit in zip(errors, limits))
    return {
        "status": "PASS" if passed else "FAIL",
        "max_abs": max(errors) if errors else 0.0,
        "claim_scope": "numerical_not_verification",
    }
