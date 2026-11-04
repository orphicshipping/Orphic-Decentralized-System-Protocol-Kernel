# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calibrated observable declaration. Execution of the RCI adapter is blocked."""

from __future__ import annotations

from datetime import datetime
from typing import Any

RCI_CLONE_ERROR = (
    "remote: Repository not found. fatal: repository "
    "'https://github.com/atomtrapping/Notations-Metrology-Adapter.git/' not found"
)


def declare(observable: dict[str, Any]) -> dict[str, Any]:
    required = {"observable_id", "unit", "clock", "calibration_ref", "uncertainty"}
    if set(observable) != required:
        raise ValueError("observable fields differ")
    stamp = datetime.fromisoformat(observable["clock"].replace("Z", "+00:00"))
    if stamp.utcoffset() is None:
        raise ValueError("clock needs a timezone")
    if not isinstance(observable["calibration_ref"], str) or not observable["calibration_ref"].startswith("sha256:"):
        raise ValueError("calibration_ref must be a digest")
    return {
        "schema": "odsp.calibrated_observable.v1",
        **observable,
        "executed_provider": False,
        "worker_blocked": RCI_CLONE_ERROR,
        "authority": {"state_admission": "not_performed", "actuation": "not_permitted"},
    }
