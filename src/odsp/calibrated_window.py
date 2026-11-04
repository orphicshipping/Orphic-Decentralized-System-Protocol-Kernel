# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Calibrated window declaration. A window is not a new measurement."""

from __future__ import annotations

from typing import Any

from odsp.calibrated_observable import declare


def declare_window(window: dict[str, Any]) -> dict[str, Any]:
    if set(window) != {"window_id", "start", "end", "observable"}:
        raise ValueError("window fields differ")
    if not isinstance(window["start"], str) or not isinstance(window["end"], str) or window["end"] <= window["start"]:
        raise ValueError("window end must be later than start")
    observable = declare(window["observable"])
    return {
        "schema": "odsp.calibrated_window.v1",
        "window_id": window["window_id"],
        "start": window["start"],
        "end": window["end"],
        "observable": observable,
        "authorizes_execution": False,
    }
