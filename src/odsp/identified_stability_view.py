# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only label for an identified-stability record. No Lyapunov solver runs."""

from __future__ import annotations

from typing import Any


def project(record: dict[str, Any]) -> dict[str, Any]:
    if record.get("schema") != "odsp.identified_stability.v1":
        raise ValueError("unsupported stability record")
    return {"schema": "odsp.identified_stability_view.v1", "status": "not_executed", "record_id": record.get("record_id")}
