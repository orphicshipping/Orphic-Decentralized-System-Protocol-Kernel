# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instrument pins. The source path is a fixed package location, not a model argument.

source_sha256 values are hashes of this repository's instrument files.
pilot_commit records the verified mirror SHA. See docs/PHASE0_REFERENCE_FREEZE.md.

The bytes that are hashed are the bytes that are returned. There is no second
read between the check and the copy into the companion.
"""

from __future__ import annotations

import hashlib
import json
import os
from importlib.resources import files
from dataclasses import dataclass
from pathlib import Path

from odsp.refusals import PIN_MISMATCH, Refusal

_PACKAGE = Path(__file__).resolve().parent
_CANONICAL = _PACKAGE / "canonical.py"
_FIXED_SOURCE = {
    "physical.covariance_propagate@1.0.1": _PACKAGE / "instruments" / "covariance.py",
    "geo.crs_reproject@1.0.0": _PACKAGE / "instruments" / "crs_reproject.py",
    "geo.control_reconcile@1.0.1": _PACKAGE / "instruments" / "control_reconcile.py",
    "geo.epoch_change@1.0.0": _PACKAGE / "instruments" / "epoch_change.py",
    "geo.band_index@1.0.0": _PACKAGE / "instruments" / "band_index.py",
    "geo.cloud_qa@1.0.0": _PACKAGE / "instruments" / "cloud_qa.py",
    "geo.scene_control@1.0.0": _PACKAGE / "instruments" / "scene_control.py",
    "logistics.operational_records@1.0.0": _PACKAGE / "instruments" / "logistics_records.py",
}
_MAX_SOURCE_BYTES = 2_000_000
_PILOT_COMMIT = "34361b982537e1d9b9cbf7aad5ed9b99cff3887f"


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
    entry: str
    needs_pyproj: bool
    evidence_count: int
    capture_types: tuple[str, ...] = ()


def _load_raw() -> dict:
    raw = json.loads(files("odsp").joinpath("pins.json").read_text(encoding="utf-8"))
    if raw.get("schema") != "odsp.instrument_pins.v1" or raw.get("origin") != "internal":
        raise PinError("Instrument pin file is not the internal pin set.")
    if raw.get("pilot_commit") != _PILOT_COMMIT:
        raise PinError("Pilot commit is not the verified mirror SHA.")
    if raw.get("pilot_repository") != "https://github.com/orphicsystems/Orphic-Decentralized-System-Pilot":
        raise PinError("Pilot repository URL is not the renamed corpus.")
    renamed = raw.get("external_repositories")
    if not isinstance(renamed, list) or not renamed:
        raise PinError("Renamed external repositories are not pinned.")
    for item in renamed:
        if item.get("flagged") is not True or not item.get("previous") or not item.get("repository") or not item.get("revision"):
            raise PinError("An external repository rename is not a flagged pin change.")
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
        relative = f"src/odsp/instruments/{path.name}" if path is not None else ""
        if path is None or item.get("source") != relative or item.get("entry") != path.name:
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
            models=tuple(item.get("models") or ()),
            source_path=path,
            entry=item["entry"],
            needs_pyproj=bool(item["needs_pyproj"]),
            evidence_count=int(item["evidence_count"]),
            capture_types=tuple(item.get("capture_types") or ()),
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


def pyproj_prefix() -> Path | None:
    """Operator-selected pyproj pin. Never taken from a model argument."""
    raw = os.environ.get("ODSP_PYPROJ_PREFIX")
    if raw:
        path = Path(os.path.abspath(raw))
    else:
        candidate = Path.home() / ".odsp-pin"
        path = candidate if candidate.is_dir() else None
        if path is None:
            return None
    if path.is_symlink() or not path.is_dir():
        raise Refusal(PIN_MISMATCH, "Pinned pyproj prefix is not a real directory.")
    if ".." in path.parts:
        raise Refusal(PIN_MISMATCH, "Pinned pyproj prefix is not a real directory.")
    return path


def verify_proj_runtime() -> Path:
    prefix = pyproj_prefix()
    if prefix is None:
        raise Refusal(PIN_MISMATCH, "Pinned pyproj runtime is not installed.")
    raw = json.loads(files("odsp").joinpath("pins.json").read_text(encoding="utf-8"))
    geo = next(item for item in raw["instruments"] if item["id"] == "geo.crs_reproject@1.0.0")
    database = prefix / "pyproj" / "proj_dir" / "share" / "proj" / "proj.db"
    if database.is_symlink() or not database.is_file():
        raise Refusal(PIN_MISMATCH, "Pinned PROJ data is not the recorded file.")
    digest = hashlib.sha256(_read_all(database)).hexdigest()
    if digest != geo["proj_db_sha256"]:
        raise Refusal(PIN_MISMATCH, "Pinned PROJ data does not match the recorded hash.")
    return prefix


def _read_all(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY)
    try:
        chunks: list[bytes] = []
        while True:
            block = os.read(fd, 1024 * 1024)
            if not block:
                break
            chunks.append(block)
    finally:
        os.close(fd)
    return b"".join(chunks)
