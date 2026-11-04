# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""covariance-artifact.v1 validation.

Adapted from the pilot src/ciw/core/covariance.py. Validation does not
symmetrize, clip, or drop off-diagonal terms. Positive-semidefinite checks use
Cholesky on the correlation of the positive-variance coordinates. NumPy is not
imported.
"""

from __future__ import annotations

import math
import re
from typing import Any

from odsp.canonical import digest_of

COVARIANCE_SCHEMA = "covariance-artifact.v1"
SYMMETRY_ATOL = 1e-12
_FIELDS = frozenset(
    {
        "schema",
        "covariance_id",
        "quantity_ids",
        "units",
        "frame",
        "reference_values",
        "matrix",
        "method",
        "basis",
        "provenance",
        "assumptions",
    }
)
_BASIS_KINDS = frozenset(
    {"observation", "calibrated_observation", "estimated_state", "parameter", "coordinate", "residual"}
)
_CONTENT_ID = re.compile(r"sha256:[0-9a-f]{64}\Z")


def _string(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _number(value: Any, name: str) -> float:
    if type(value) not in (int, float):
        raise ValueError(f"{name} must be a finite JSON number, not a boolean")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite JSON number")
    return result


def covariance_identity(artifact: dict[str, Any]) -> str:
    return digest_of({key: value for key, value in artifact.items() if key != "covariance_id"})


def _cholesky_ok(matrix: list[list[float]]) -> bool:
    size = len(matrix)
    lower = [[0.0] * size for _ in range(size)]
    for i in range(size):
        for j in range(i + 1):
            total = matrix[i][j] - sum(lower[i][k] * lower[j][k] for k in range(j))
            if i == j:
                if total < -1e-10:
                    return False
                lower[i][j] = math.sqrt(max(total, 0.0))
            elif lower[j][j] == 0.0:
                if abs(total) > 1e-10:
                    return False
            else:
                lower[i][j] = total / lower[j][j]
    return True


def _validate_matrix(matrix: Any, size: int) -> None:
    if not isinstance(matrix, list) or len(matrix) != size:
        raise ValueError("matrix shape must match the ordered quantities")
    for row in matrix:
        if not isinstance(row, list) or len(row) != size:
            raise ValueError("matrix must be square in the declared quantity order")
        for value in row:
            _number(value, "matrix entry")
    diagonal = [float(matrix[index][index]) for index in range(size)]
    if any(value < 0 for value in diagonal):
        raise ValueError("Covariance variances must be nonnegative")
    for index, variance in enumerate(diagonal):
        if variance == 0 and any(matrix[index][other] != 0 or matrix[other][index] != 0 for other in range(size)):
            raise ValueError("Zero variance requires an exactly zero covariance row and column")
    active = [index for index, variance in enumerate(diagonal) if variance > 0]
    if not active:
        return
    scales = [math.sqrt(diagonal[index]) for index in active]
    correlation = []
    for row, source_row in enumerate(active):
        correlation.append([])
        for column, source_column in enumerate(active):
            value = (float(matrix[source_row][source_column]) / scales[row]) / scales[column]
            if not math.isfinite(value):
                raise ValueError("Covariance has nonfinite normalized correlation")
            correlation[row].append(value)
    for row in range(len(active)):
        for column in range(len(active)):
            if abs(correlation[row][column] - correlation[column][row]) > SYMMETRY_ATOL:
                raise ValueError("Covariance must be symmetric in correlation coordinates")
    if not _cholesky_ok(correlation):
        raise ValueError("Covariance must be positive semidefinite in correlation coordinates")


def validate_covariance_artifact(artifact: dict[str, Any]) -> None:
    if not isinstance(artifact, dict) or set(artifact) != _FIELDS:
        raise ValueError("Covariance artifact fields are not the pinned set")
    if artifact["schema"] != COVARIANCE_SCHEMA:
        raise ValueError("Unsupported covariance schema")
    quantities = artifact["quantity_ids"]
    if not isinstance(quantities, list) or not quantities or len(set(quantities)) != len(quantities):
        raise ValueError("quantity_ids must be unique")
    for item in quantities:
        _string(item, "quantity_ids entry")
    units = artifact["units"]
    if not isinstance(units, list) or len(units) != len(quantities):
        raise ValueError("units must match quantity_ids")
    for item in units:
        _string(item, "units entry")
    _string(artifact["frame"], "frame")
    _string(artifact["method"], "method")
    basis = artifact["basis"]
    if not isinstance(basis, dict) or basis.get("kind") not in _BASIS_KINDS:
        raise ValueError("basis.kind is not pinned")
    provenance = artifact["provenance"]
    if not isinstance(provenance, dict):
        raise ValueError("provenance must be an object")
    for name in ("source_evidence_ids", "source_covariance_ids"):
        entries = provenance.get(name, [])
        if not isinstance(entries, list):
            raise ValueError(f"{name} must be a list")
        for entry in entries:
            if not isinstance(entry, str) or _CONTENT_ID.fullmatch(entry) is None:
                raise ValueError(f"{name} entries must be sha256 content identities")
    if not isinstance(artifact["assumptions"], list):
        raise ValueError("assumptions must be a list")
    _validate_matrix(artifact["matrix"], len(quantities))
    if artifact["covariance_id"] != covariance_identity(artifact):
        raise ValueError("covariance_id does not match the content")
