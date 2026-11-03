# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instrument pins. The source path is a fixed package location, not a model argument.

source_sha256 values are hashes of this repository's instrument files. They are
not checksums read from the pilot. See docs/PHASE0_REFERENCE_FREEZE.md.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from odsp.refusals import PIN_MISMATCH, Refusal

_PACKAGE = Path(__file__).resolve().parent
_PIN_FILE = _PACKAGE / "pins.json"
_FIXED_SOURCE = {
    "physical.covariance_propagate@1.0.0": _PACKAGE / "instruments" / "covariance.py",
}


class PinError(Exception):
    pass


@dataclass(frozen=True)
class InstrumentPin:
    instrument_id: str
    name: str
    version: str
    source_sha256: str
    input_schema: str
    capture_type: str
    models: tuple[str, ...]
    source_path: Path


def pin_index() -> dict[str, InstrumentPin]:
    raw = json.loads(_PIN_FILE.read_text(encoding="utf-8"))
    if raw.get("schema") != "odsp.instrument_pins.v1" or raw.get("origin") != "internal":
        raise PinError("Instrument pin file is not the internal pin set.")
    if raw.get("pilot_commit") is not None:
        raise PinError("Pilot commit was not observed. The pin file must not invent one.")
    found: dict[str, InstrumentPin] = {}
    for item in raw["instruments"]:
        instrument_id = item["id"]
        path = _FIXED_SOURCE.get(instrument_id)
        if path is None or item.get("source") != "src/odsp/instruments/covariance.py":
            raise PinError("Pin source is not the fixed package instrument.")
        pin = InstrumentPin(
            instrument_id=instrument_id,
            name=item["name"],
            version=item["version"],
            source_sha256=item["source_sha256"],
            input_schema=item["input_schema"],
            capture_type=item["capture_type"],
            models=tuple(item["models"]),
            source_path=path,
        )
        _assert_hash(pin)
        found[instrument_id] = pin
    return found


def _assert_hash(pin: InstrumentPin) -> None:
    digest = hashlib.sha256(pin.source_path.read_bytes()).hexdigest()
    if digest != pin.source_sha256:
        raise Refusal(
            PIN_MISMATCH,
            "Pinned instrument bytes do not match the internal pin.",
        )


def instrument_source(instrument_id: str) -> str:
    pin = pin_index()[instrument_id]
    return pin.source_path.read_text(encoding="utf-8")
