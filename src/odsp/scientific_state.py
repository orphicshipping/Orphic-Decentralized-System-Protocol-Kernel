# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only state projection. Adapted from the pilot scientific_state.py.

Projection is not a new estimate. The RCI checkout is not present.
"""

from __future__ import annotations

from typing import Any

RCI_CLONE_ERROR = (
    "remote: Repository not found. fatal: repository "
    "'https://github.com/atomtrapping/Notations-Metrology-Adapter.git/' not found"
)
STAGES = frozenset({"prior", "posterior", "reconciled", "output_covariance"})


def project_state(result: dict[str, Any], *, stage: str, entity_id: str) -> dict[str, Any]:
    if stage not in STAGES:
        raise ValueError("Select a declared stage; innovations are not state estimates")
    if not isinstance(entity_id, str) or not entity_id.strip():
        raise ValueError("entity_id is required")
    if result.get("instrument") == "org.notationsystems.rci":
        raise RuntimeError("RCI state projection blocked: " + RCI_CLONE_ERROR)
    data = result.get("data")
    if not isinstance(data, dict) or "covariance" not in data:
        raise ValueError("Select an exact retained covariance; no mean is invented")
    return {
        "schema": "odsp.scientific_state.v1",
        "entity_id": entity_id,
        "stage": stage,
        "semantics": "reference",
        "covariance": data["covariance"],
        "mean_invented": False,
        "executed_provider": False,
    }
