# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Load the capability map. The file is the status. Callers do not upgrade it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

_PATH = Path(__file__).resolve().parents[2] / "capabilities" / "families.json"
_ALLOWED = frozenset({"QUALIFIED", "IMPLEMENTED-LOCAL", "SPECIFIED", "OUT-OF-SCOPE"})


def load_families() -> dict[str, Any]:
    document = json.loads(_PATH.read_text(encoding="utf-8"))
    if document.get("schema") != "odsp.capability_families.v1":
        raise ValueError("capability map schema")
    families = document["families"]
    if len(families) != 10:
        raise ValueError("the map has ten instrument families")
    for family in families:
        for capability in family["capabilities"]:
            if capability["status"] not in _ALLOWED:
                raise ValueError("unknown capability status")
            if capability["status"] == "QUALIFIED" and not capability.get("evidence"):
                raise ValueError("a qualified capability needs evidence")
    return document


def summary_counts() -> dict[str, int]:
    counts = {status: 0 for status in sorted(_ALLOWED)}
    for family in load_families()["families"]:
        for capability in family["capabilities"]:
            counts[capability["status"]] += 1
    return counts
