# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operation registration. Saved files never load code.

The pilot grammar is `name.vN` (src/ciw/operations/registry.py). V1.0 instrument
ids use `name@x.y.z`. Both are accepted. `default_registry` registers only the
pinned internal instruments. The pilot entries for oscillator, polymer,
manufacturing, glTF, and HOOMD are dropped with those workflows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

_PILOT = re.compile(r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_-]*)*\.v[1-9][0-9]*$")
_SEMVER = re.compile(r"^[a-z][a-z0-9_-]*(?:\.[a-z][a-z0-9_.-]*)*@[0-9]+\.[0-9]+\.[0-9]+$")
_ROLES = frozenset({"analysis", "state_estimator", "calibration", "verification", "decision", "backend"})


class RegistryRefusal(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def valid_operation_id(value: object) -> bool:
    return isinstance(value, str) and (_PILOT.fullmatch(value) is not None or _SEMVER.fullmatch(value) is not None)


@dataclass(frozen=True)
class Operation:
    operation_id: str
    role: str
    execute: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]]
    runtime_identity: Callable[[], dict[str, Any]]

    def descriptor(self) -> dict[str, str]:
        return {"operation_id": self.operation_id, "role": self.role}


class OperationRegistry:
    def __init__(self) -> None:
        self._operations: dict[str, Operation] = {}

    def register(self, operation: Operation) -> None:
        if operation.operation_id in self._operations:
            raise ValueError(f"Operation already registered: {operation.operation_id}")
        if not valid_operation_id(operation.operation_id) or operation.role not in _ROLES:
            raise ValueError("An operation needs a versioned identity and an explicit role")
        self._operations[operation.operation_id] = operation

    def get(self, operation_id: str) -> Operation:
        if operation_id not in self._operations:
            raise RegistryRefusal("operation_unavailable")
        return self._operations[operation_id]

    def describe(self) -> list[dict[str, str]]:
        return [item.descriptor() for item in self._operations.values()]


def _handlers() -> dict[str, Callable[[dict[str, Any]], dict[str, Any]]]:
    from odsp.instruments.band_index import INSTRUMENT_ID as band_id
    from odsp.instruments.band_index import index_capture
    from odsp.instruments.cloud_qa import INSTRUMENT_ID as cloud_id
    from odsp.instruments.cloud_qa import summarize
    from odsp.instruments.control_reconcile import INSTRUMENT_ID as reconcile_id
    from odsp.instruments.control_reconcile import reconcile
    from odsp.instruments.covariance import INSTRUMENT_ID as covariance_id
    from odsp.instruments.covariance import propagate
    from odsp.instruments.crs_reproject import INSTRUMENT_ID as reproject_id
    from odsp.instruments.crs_reproject import reproject
    from odsp.instruments.epoch_change import INSTRUMENT_ID as epoch_id
    from odsp.instruments.epoch_change import detect
    from odsp.instruments.logistics_records import INSTRUMENT_ID as logistics_id
    from odsp.instruments.logistics_records import read_records
    from odsp.instruments.scene_control import INSTRUMENT_ID as scene_id
    from odsp.instruments.scene_control import bind

    return {
        covariance_id: propagate,
        reproject_id: reproject,
        reconcile_id: reconcile,
        epoch_id: detect,
        band_id: index_capture,
        cloud_id: summarize,
        scene_id: bind,
        logistics_id: read_records,
    }


def default_registry() -> OperationRegistry:
    """Declarative registry of pinned instruments. Saved files do not load code."""
    from odsp.pins import pin_index

    registry = OperationRegistry()
    handlers = _handlers()

    def _execute(run: dict[str, Any], parameters: dict[str, Any], *, name: str) -> dict[str, Any]:
        del run
        job = parameters.get("job") if isinstance(parameters, dict) else None
        if not isinstance(job, dict) or job.get("instrument_id") != name:
            raise ValueError("declarative dispatch needs the instrument job")
        result = dict(handlers[name](job))
        result["executed_by"] = name
        result["execution"] = "in_process"
        return result

    def _identity(name: str) -> dict[str, Any]:
        return {"provider": "odsp", "operation_id": name, "execution": "in_process"}

    for pin in pin_index().values():
        operation_id = pin.instrument_id
        if operation_id not in handlers:
            raise ValueError("pinned instrument has no declarative handler")
        registry.register(
            Operation(
                operation_id,
                "analysis",
                lambda run, parameters, name=operation_id: _execute(run, parameters, name=name),
                lambda name=operation_id: _identity(name),
            )
        )
    return registry
