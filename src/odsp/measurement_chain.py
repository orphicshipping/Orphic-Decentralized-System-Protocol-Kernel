# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measurement-chain catalog. Adapted from the pilot measurement_chain.py.

Cataloguing retained steps does not execute a native provider.
"""

from __future__ import annotations

from typing import Any


def catalog_steps(bundle: dict[str, Any]) -> list[dict[str, str]]:
    steps = bundle.get("steps")
    if not isinstance(steps, list) or not steps:
        raise ValueError("measurement chain needs retained steps")
    catalog = []
    seen = set()
    for step in steps:
        step_id = step.get("step_id")
        role = step.get("role")
        if not isinstance(step_id, str) or not isinstance(role, str) or step_id in seen:
            raise ValueError("each chain step needs a unique id and role")
        seen.add(step_id)
        catalog.append({"step_id": step_id, "role": role, "executed_here": "false"})
    return catalog
