# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Residual view. Adapted from the pilot residual_view.py.

The view copies retained diagnostics. It does not invent a joint covariance
or a false-alarm probability.
"""

from __future__ import annotations

from typing import Any


def project(record: dict[str, Any]) -> dict[str, Any]:
    policy = record["policy"]
    rows = record["rows"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("residual view needs retained rows")
    return {
        "schema": "odsp.residual_view.v1",
        "rows": [
            {
                "t": row["t"],
                "residual": row["residual"],
                "unit": row["unit"],
            }
            for row in rows
        ],
        "cusum": {
            "threshold": policy["cusum"]["threshold"],
            "drift": policy["cusum"]["drift"],
            "probability": None,
        },
        "joint_covariance": None,
        "interpretation": "No joint covariance is declared, so none is manufactured.",
    }
