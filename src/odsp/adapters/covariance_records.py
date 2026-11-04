# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Covariance record checks. Adapted from the pilot adapters/covariance_records.py.

Validation does not execute FSRT or JSPT.
"""

from __future__ import annotations

from typing import Any

from odsp.covariance_artifact import _cholesky_ok

AUTHORITY = {"state_estimation": "not_performed", "physical_accuracy": "not_established"}


def validate_snapshot(record: dict[str, Any]) -> dict[str, Any]:
    if record.get("schema") != "odsp.covariance_record.v1":
        raise ValueError("unsupported covariance record")
    matrix = record.get("matrix")
    if not isinstance(matrix, list) or not matrix or any(len(row) != len(matrix) for row in matrix):
        raise ValueError("covariance matrix must be square")
    if any(matrix[i][j] != matrix[j][i] for i in range(len(matrix)) for j in range(len(matrix))):
        raise ValueError("covariance matrix must be symmetric")
    if not _cholesky_ok([[float(value) for value in row] for row in matrix]):
        raise ValueError("covariance matrix is not positive semidefinite")
    return {"schema": record["schema"], "admitted_as_evidence": False, "authority": dict(AUTHORITY)}
