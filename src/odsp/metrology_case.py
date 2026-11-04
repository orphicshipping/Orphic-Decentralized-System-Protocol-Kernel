# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Minimal ciw.metrology-case.v1 check.

Adapted from the pilot src/ciw/metrology_contract.py field limits. Registration
does not grant physical qualification. The freight and lean profiles are
recognized and not executed.
"""

from __future__ import annotations

import re
from typing import Any

SCHEMA = "ciw.metrology-case.v1"
PROFILES = {
    "sampled-plane.v1": "metrology.sampled-plane.v1",
    "freight-envelope.v1": "metrology.freight-envelope.v1",
    "visible-lean.v1": "metrology.visible-lean.v1",
}
_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,159}$")


def validate_metrology_case(value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("metrology case must be an object")
    if value.get("schema") != SCHEMA:
        raise ValueError("unsupported metrology schema")
    profile = value.get("profile")
    if profile not in PROFILES:
        raise ValueError("unsupported metrology profile")
    reference = value.get("reference")
    if not isinstance(reference, str) or _REF.fullmatch(reference) is None:
        raise ValueError("reference is not a bounded token")
    points = value.get("points_m")
    if not isinstance(points, list) or not 1 <= len(points) <= 256:
        raise ValueError("points_m must contain 1..256 xyz triples")
    for point in points:
        if not isinstance(point, list) or len(point) != 3:
            raise ValueError("points_m entries must be xyz")
        for item in point:
            if isinstance(item, bool) or not isinstance(item, (int, float)):
                raise ValueError("coordinate is not finite")
    return {
        "schema": SCHEMA,
        "profile": profile,
        "operation": PROFILES[profile],
        "reference": reference,
        "points_m": points,
        "authority": {
            "physical_qualification": "not_established",
            "calibration_authenticity": "not_established",
            "state_admission": "not_performed",
            "actuation": "not_permitted",
        },
    }
