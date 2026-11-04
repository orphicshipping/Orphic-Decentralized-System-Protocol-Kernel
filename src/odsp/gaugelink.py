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
PHYSICAL_CLOCKS = "BLOCKED physical clocks are an independent gate; no clock hardware is attached."
ARM_SBC = "BLOCKED ARM/SBC hardware is not available in this environment."
PRODUCTION_TRANSPORT = "BLOCKED production transport is not configured."
NATIVE_SP1 = "BLOCKED native SP1 is not in this build."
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


def project_sample(sample: dict[str, Any], *, original: bytes) -> dict[str, Any]:
    """Withhold a flagged record. Keep its bytes, value, flags, and identity.

    From docs/GAUGELINK_SCIENTIFIC_GUARDS.md at odsp-pilot-extract 34361b98.
    An unfamiliar flag is not treated as benign, and the sample is not dropped.
    """
    flags = sample.get("quality_flags", [])
    if not isinstance(flags, list) or not isinstance(original, bytes):
        return _refused("A GaugeLink sample needs a flag list and its original bytes.")
    body = {
        "value": sample.get("value"),
        "quality_flags": list(flags),
        "identity": sample.get("identity"),
        "original_bytes": original,
        "authorizes_execution": False,
        "live": LIVE_BLOCKED,
    }
    if flags:
        return {
            **body,
            "status": "withheld",
            "code": "quality_flags_require_review",
            "included_in_mean": False,
        }
    return {
        **body,
        "status": "available",
        "code": "no_flags_declared",
        "quality_note": "No flags declared",
        "included_in_mean": True,
    }


def scalar_study(samples: list[dict[str, Any]], *, originals: list[bytes]) -> dict[str, Any]:
    """Refuse a study that contains any flagged sample instead of averaging the rest."""
    if len(samples) != len(originals):
        return _refused("Each GaugeLink sample needs its own original bytes.")
    projected = [project_sample(sample, original=raw) for sample, raw in zip(samples, originals)]
    if any(item.get("status") == "refused" for item in projected):
        return _refused("A GaugeLink sample could not be projected.")
    if any(sample.get("quality_flags") for sample in samples):
        return {
            "status": "refused",
            "code": "quality_flags_require_review",
            "mean": None,
            "samples": projected,
            "authorizes_execution": False,
            "live": LIVE_BLOCKED,
            "physical_clocks": PHYSICAL_CLOCKS,
            "arm_sbc": ARM_SBC,
            "production_transport": PRODUCTION_TRANSPORT,
            "native_sp1": NATIVE_SP1,
        }
    values = [item["value"] for item in projected]
    mean = sum(values) / len(values) if values else None
    return {
        "status": "ok",
        "code": "no_flags_declared",
        "mean": mean,
        "samples": projected,
        "authorizes_execution": False,
        "live": LIVE_BLOCKED,
    }
