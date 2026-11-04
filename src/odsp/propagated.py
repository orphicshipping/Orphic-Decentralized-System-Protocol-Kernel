# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""First-order covariance push J C J^T.

The arithmetic is the linear map in Notations-Sensitivity-Testbed
src/sensitivity/covariance.py at d910f5a1d7f6dd5f2dd87dfca66990f714f97b18.
This module does not import NumPy. Positive-semidefinite checks use the
kernel correlation Cholesky.
"""

from __future__ import annotations

from odsp.covariance_artifact import _validate_matrix


def _rows(matrix: list[list[float]], name: str) -> list[list[float]]:
    if not matrix or not all(isinstance(row, list) and row for row in matrix):
        raise ValueError(f"{name} must be a matrix")
    width = len(matrix[0])
    if any(len(row) != width for row in matrix):
        raise ValueError(f"{name} must be rectangular")
    return [[float(value) for value in row] for row in matrix]


def _multiply(left: list[list[float]], right: list[list[float]]) -> list[list[float]]:
    if len(left[0]) != len(right):
        raise ValueError("matrix product shapes disagree")
    return [
        [sum(left[row][k] * right[k][column] for k in range(len(right))) for column in range(len(right[0]))]
        for row in range(len(left))
    ]


def _transpose(matrix: list[list[float]]) -> list[list[float]]:
    return [list(column) for column in zip(*matrix)]


def first_order_covariance(jacobian: list[list[float]], covariance: list[list[float]]) -> list[list[float]]:
    jac = _rows(jacobian, "jacobian")
    cov = _rows(covariance, "covariance")
    _validate_matrix(cov, len(cov))
    if len(jac[0]) != len(cov):
        raise ValueError("Jacobian columns must match the covariance order")
    pushed = _multiply(_multiply(jac, cov), _transpose(jac))
    _validate_matrix(pushed, len(pushed))
    return pushed
