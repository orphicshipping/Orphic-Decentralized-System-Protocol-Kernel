# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instrument pins. The source path is a fixed package location, not a model argument.

source_sha256 values are hashes of this repository's instrument files. They are
not checksums read from the pilot. See docs/PHASE0_REFERENCE_FREEZE.md.

The bytes that are hashed are the bytes that are returned. There is no second
read between the check and the copy into the companion.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from odsp.refusals import PIN_MISMATCH, Refusal

_PACKAGE = Path(__file__).resolve().parent
_PIN_FILE = _PACKAGE / "pins.json"
_CANONICAL = _PACKAGE / "canonical.py"
_FIXED_SOURCE = {
    "physical.covariance_propagate@1.0.1": _PACKAGE / "instruments" / "covariance.py",
}
_MAX_SOURCE_BYTES = 2_000_000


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


def _load_raw() -> dict:
    raw = json.loads(_PIN_FILE.read_text(encoding="utf-8"))
    if raw.get("schema") != "odsp.instrument_pins.v1" or raw.get("origin") != "internal":
        raise PinError("Instrument pin file is not the internal pin set.")
    if raw.get("pilot_commit") is not None:
        raise PinError("Pilot commit was not observed. The pin file must not invent one.")
    canonical = raw.get("canonical")
    if not isinstance(canonical, dict) or canonical.get("source") != "src/odsp/canonical.py":
        raise PinError("Canonical encoder pin is missing.")
    if not isinstance(canonical.get("sha256"), str):
        raise PinError("Canonical encoder pin is missing.")
    return raw


def pin_index() -> dict[str, InstrumentPin]:
    raw = _load_raw()
    canonical_sha = raw["canonical"]["sha256"]
    _read_verified(_CANONICAL, canonical_sha)
    found: dict[str, InstrumentPin] = {}
    for item in raw["instruments"]:
        instrument_id = item["id"]
        path = _FIXED_SOURCE.get(instrument_id)
        if path is None or item.get("source") != "src/odsp/instruments/covariance.py":
            raise PinError("Pin source is not the fixed package instrument.")
        if item.get("canonical_sha256") != canonical_sha:
            raise PinError("Instrument pin does not cover canonical.py.")
        if item.get("flagged") is not True:
            raise PinError("The canonical.py pin change is not flagged.")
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
        _read_verified(pin.source_path, pin.source_sha256)
        found[instrument_id] = pin
    return found


def _read_verified(path: Path, expected: str) -> bytes:
    fd = os.open(path, os.O_RDONLY)
    try:
        chunks: list[bytes] = []
        total = 0
        while True:
            block = os.read(fd, 1024 * 1024)
            if not block:
                break
            total += len(block)
            if total > _MAX_SOURCE_BYTES:
                raise Refusal(PIN_MISMATCH, "Pinned instrument bytes do not match the internal pin.")
            chunks.append(block)
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if hashlib.sha256(data).hexdigest() != expected:
        raise Refusal(PIN_MISMATCH, "Pinned instrument bytes do not match the internal pin.")
    return data


def canonical_source() -> str:
    raw = _load_raw()
    return _read_verified(_CANONICAL, raw["canonical"]["sha256"]).decode("utf-8")


def instrument_source(instrument_id: str) -> str:
    pins = pin_index()
    pin = pins[instrument_id]
    # One read verifies the hash and supplies the bytes copied into the companion.
    # pin_index() also verifies, but the bytes executed are these, not a later reread.
    return _read_verified(pin.source_path, pin.source_sha256).decode("utf-8")
