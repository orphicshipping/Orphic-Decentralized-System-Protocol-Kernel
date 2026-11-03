# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Structural run.v1 checks.

Adapted from the pilot src/ciw/core/records.py validate_run_structure. NumPy is
not used. Null channel samples stay missing; they are not rewritten as zero.
"""

from __future__ import annotations

import math
from typing import Any

RUN_SCHEMA = "run.v1"


def _mapping(value: Any, name: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be an object")
    return value


def _string(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be a finite number")
    return result


def _finite_tree(value: Any, name: str = "record") -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{name} keys must be strings")
            _finite_tree(child, f"{name}.{key}")
    elif isinstance(value, list):
        for index, child in enumerate(value):
            _finite_tree(child, f"{name}[{index}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        _number(value, name)
    elif value is not None and not isinstance(value, (str, bool)):
        raise ValueError(f"{name} must contain only JSON-compatible values")


def validate_run_structure(run: dict[str, Any]) -> None:
    _mapping(run, "run")
    if run.get("run_schema", RUN_SCHEMA) != RUN_SCHEMA:
        raise ValueError("Unsupported run schema")
    for name in ("run_id", "evidence_id", "instrument"):
        _string(run.get(name), name)
    _finite_tree(run, "run")
    metadata = _mapping(run.get("metadata"), "metadata")
    duration = _number(metadata.get("duration_s"), "duration_s")
    if duration <= 0:
        raise ValueError("duration_s must be positive")
    count = metadata.get("sample_count")
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("sample_count must be a positive integer")
    frame = _string(metadata.get("coordinate_frame"), "coordinate_frame")
    _mapping(metadata.get("provenance"), "metadata.provenance")
    time = run.get("time_s")
    if not isinstance(time, list) or len(time) != count:
        raise ValueError("time_s length must match sample_count")
    previous = -math.inf
    for timestamp in time:
        timestamp = _number(timestamp, "time_s entry")
        if not 0 <= timestamp < duration or timestamp <= previous:
            raise ValueError("time_s must be nonnegative, strictly increasing, and below duration_s")
        previous = timestamp
    channels = _mapping(run.get("channels"), "channels")
    if not channels:
        raise ValueError("channels must contain at least one source channel")
    for name, channel in channels.items():
        _string(name, "channel name")
        channel = _mapping(channel, f"channels.{name}")
        _string(channel.get("unit"), f"channels.{name}.unit")
        values = channel.get("values")
        if not isinstance(values, list) or len(values) != count:
            raise ValueError(f"channel {name} length must match sample_count")
        for value in values:
            if value is not None:
                _number(value, f"channels.{name}.values entry")
    render = _mapping(run.get("render", {}), "render")
    if render and render.get("coordinate_frame") != frame:
        raise ValueError("render coordinate_frame must match the source frame")
