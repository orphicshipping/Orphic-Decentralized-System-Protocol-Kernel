# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only projection of a measurement-chain catalog."""

from __future__ import annotations

from typing import Any

from odsp.measurement_chain import catalog_steps


def project(bundle: dict[str, Any]) -> dict[str, Any]:
    return {"schema": "odsp.measurement_chain_view.v1", "steps": catalog_steps(bundle), "authorizes_execution": False}
