# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exact-rational J C J^T check.

Adapted from the pilot src/ciw/polyglot_uncertainty.py reference_check
(lines 99-128 at HEAD 34361b98). The native-interop problem wrapper is not
ported. Repair of a covariance is refused by the zero-erasure check.
"""

from __future__ import annotations

import math
from fractions import Fraction

POLICY = {"relative": 1e-10, "roundoff_factor": 256, "repair": "forbidden"}


def _finite(value: float) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("covariance entry is not finite")
    return number


def jacobian_check(
    jacobian_row_major: list[float],
    covariance: list[list[float]],
    matrix: list[list[float]],
) -> dict[str, object]:
    """Return the pilot check record when matrix matches J C J^T within budget."""
    n = len(covariance)
    m = len(matrix)
    if len(jacobian_row_major) != m * n:
        raise ValueError("Jacobian shape differs")
    if any(len(row) != n for row in covariance) or any(len(row) != m for row in matrix):
        raise ValueError("Covariance output shape differs")
    fraction = lambda value: Fraction.from_float(_finite(value))  # noqa: E731
    max_ratio = 0.0
    for row in range(m):
        for column in range(m):
            terms = [
                fraction(jacobian_row_major[row * n + k])
                * fraction(covariance[k][ell])
                * fraction(jacobian_row_major[column * n + ell])
                for k in range(n)
                for ell in range(n)
            ]
            exact = sum(terms, Fraction())
            observed = fraction(matrix[row][column])
            if exact and not observed:
                raise ValueError("Propagation erased nonzero covariance")
            budget = (
                fraction(POLICY["relative"]) * abs(exact)
                + Fraction(256, 2**52) * sum(map(abs, terms), Fraction())
            )
            error = abs(observed - exact)
            if error > budget:
                raise ValueError("Native covariance differs from independent rational reference")
            if budget:
                max_ratio = max(max_ratio, float(error / budget))
    return {
        "schema": "notation.linear-uncertainty-check.v1",
        "method": "python-exact-rational-congruence",
        "outcome": "passed",
        "max_budget_fraction": max_ratio,
        "policy": dict(POLICY),
    }
