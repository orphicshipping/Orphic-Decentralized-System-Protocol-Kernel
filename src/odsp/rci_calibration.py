# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Linear calibration y = scale * (raw - zero_raw).

Ported from Notations-Metrology-Adapter instrument_chain/calibration.py and
the first-order uncertainty sum in ciw_adapter.calibrate at
f863bdd69d49224e0cdc871943bbb052e5b0a975. Affine is the same map for that
release. This is a declared conversion, not a certificate.
"""

from __future__ import annotations

from typing import Any

from odsp.propagated import first_order_covariance

REPOSITORY = "orphicsystems/Notations-Metrology-Adapter"
REVISION = "f863bdd69d49224e0cdc871943bbb052e5b0a975"
PREVIOUS_REPOSITORY = "atomtrapping/Notations-Metrology-Adapter"
MIRROR_LIMIT = (
    REPOSITORY
    + "@"
    + REVISION
    + " supplies the linear calibration adapter. It does not supply an identified-design or clearance worker."
)


def _eye(size: int, scale: float) -> list[list[float]]:
    return [[scale if row == column else 0.0 for column in range(size)] for row in range(size)]


def _add(left: list[list[float]], right: list[list[float]]) -> list[list[float]]:
    return [[left[row][column] + right[row][column] for column in range(len(left[0]))] for row in range(len(left))]


def _scale(matrix: list[list[float]], factor: float) -> list[list[float]]:
    return [[factor * value for value in row] for row in matrix]


def calibrate_linear(
    raws: list[float],
    *,
    scale: float,
    zero: float,
    raw_min: float,
    raw_max: float,
    sigma: float,
    parameter_covariance: list[list[float]],
    raw_covariance: list[list[float]],
) -> dict[str, Any]:
    if not raws:
        raise ValueError("Calibration needs at least one raw reading")
    values: list[float] = []
    for raw in raws:
        number = float(raw)
        if number < raw_min or number > raw_max:
            raise ValueError("raw outside declared calibration range")
        values.append(scale * (number - zero))
    jacobian = [[float(raw) - zero, -scale] for raw in raws]
    parameter = first_order_covariance(jacobian, parameter_covariance)
    raw_part = _scale(raw_covariance, scale * scale)
    residual = _eye(len(raws), sigma * sigma)
    output = _add(_add(parameter, raw_part), residual)
    return {
        "repository": REPOSITORY,
        "revision": REVISION,
        "method": "linear",
        "values": values,
        "output_covariance": output,
        "authorizes_admission": False,
        "traceability": "none_claimed",
    }
