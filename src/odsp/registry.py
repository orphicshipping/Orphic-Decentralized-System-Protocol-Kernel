# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operation registration. Saved files never load code.

The pilot grammar is `name.vN` (src/ciw/operations/registry.py). V1.0 instrument
ids use `name@x.y.z`. Both are accepted. The pilot default_registry, which
pulls oscillator, polymer, and manufacturing workflows, is not ported.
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
