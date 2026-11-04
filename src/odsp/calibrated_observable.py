# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calibrated observable declaration. The linear conversion is rci_calibration."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from odsp.rci_calibration import REPOSITORY, REVISION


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
        "provider_repository": REPOSITORY,
        "provider_revision": REVISION,
        "authority": {"state_admission": "not_performed", "actuation": "not_permitted"},
    }
