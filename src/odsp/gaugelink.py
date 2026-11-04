# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GaugeLink read-only acquisition contract.

A recorded journal and a deterministic simulator emit the same record shape.
The live OPC UA / SensorThings path is specified and blocked until a named,
authorized device exists.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from odsp.canonical import canonical_bytes, sha256_digest

LIVE_PATH = "SPECIFIED"
LIVE_BLOCKED = "BLOCKED pending a named, authorized device. Boundaries: OPC UA and OGC SensorThings. No device is connected."
_FIELDS = ("device_id", "calibration_ref", "unit", "clock", "uncertainty", "value")


def reading(device_id: str, calibration_ref: str, unit: str, clock: str, uncertainty: float, value: float) -> dict[str, Any]:
    if not calibration_ref.startswith("sha256:") or len(calibration_ref) != 71:
        raise ValueError("calibration_ref must be a digest")
    if uncertainty < 0:
        raise ValueError("uncertainty must be nonnegative")
    record = {
        "schema": "odsp.gaugelink.v1",
        "device_id": device_id,
        "calibration_ref": calibration_ref,
        "unit": unit,
        "clock": clock,
        "uncertainty": uncertainty,
        "value": value,
        "mode": "read_only",
        "actuation": "not_permitted",
    }
    record["identity"] = sha256_digest(canonical_bytes({key: record[key] for key in _FIELDS}))
    return record


def _refused(message: str) -> dict[str, Any]:
    return {
        "status": "refused",
        "code": "invalid_argument",
        "message": message,
        "authorizes_execution": False,
        "samples": [],
    }


def replay_journal(raw: bytes) -> list[dict[str, Any]] | dict[str, Any]:
    try:
        document = json.loads(raw.decode("utf-8"), parse_constant=lambda token: (_ for _ in ()).throw(ValueError(token)))
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return _refused("Journal is not JSON without non-finite numbers.")
    if not isinstance(document, dict) or document.get("schema") != "odsp.gaugelink-journal.v1":
        return _refused("unsupported journal")
    samples = document.get("samples")
    if not isinstance(samples, list):
        return _refused("Journal samples are not a list.")
    try:
        return [reading(**sample) for sample in samples]
    except (TypeError, ValueError) as exc:
        return _refused(str(exc))


def simulate(device_id: str, calibration_ref: str, unit: str, clock: str, uncertainty: float, seed: int) -> dict[str, Any]:
    """Deterministic stand-in. The value is a function of the seed, not a measurement."""
    digest = hashlib.sha256(f"{device_id}:{seed}".encode("ascii")).digest()
    value = int.from_bytes(digest[:4], "big") / 1e6
    simulated = reading(device_id, calibration_ref, unit, clock, uncertainty, value)
    simulated["origin"] = "simulator"
    simulated["live"] = LIVE_BLOCKED
    return simulated


def same_contract(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return all(left[key] == right[key] for key in ("schema", "device_id", "calibration_ref", "unit", "clock", "uncertainty", "mode"))
