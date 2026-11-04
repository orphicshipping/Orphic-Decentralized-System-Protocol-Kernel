# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Declarative operation runner.

Adapted from the pilot src/ciw/operations/runner.py seal/execute path. The
per-operation branches (polymer, HOOMD, glTF, hardware) are not copied. The
registered callable is the only execution step. The pivot_root companion
remains the default sandbox for instrument bytes.
"""

from __future__ import annotations

import copy
from typing import Any

from odsp.canonical import digest_of
from odsp.pilot_records import validate_run_structure
from odsp.registry import OperationRegistry, RegistryRefusal


def seal(record: dict[str, Any]) -> dict[str, Any]:
    body = {key: value for key, value in record.items() if key != "record_digest"}
    sealed = dict(record)
    sealed["record_digest"] = digest_of(body)
    return sealed


def check_seal(record: dict[str, Any]) -> None:
    if record.get("record_digest") != digest_of({key: value for key, value in record.items() if key != "record_digest"}):
        raise ValueError("Operation record integrity mismatch")


def execute(registry: OperationRegistry, run: dict[str, Any], operation_id: str, parameters: dict[str, Any]) -> dict[str, Any]:
    run = copy.deepcopy(run)
    parameters = copy.deepcopy(parameters)
    execution: dict[str, Any] = {
        "schema": "odsp.execution.v1",
        "operation_id": operation_id,
        "run_id": run.get("run_id"),
        "status": "refused",
        "result": None,
    }
    try:
        validate_run_structure(run)
        operation = registry.get(operation_id)
        data = operation.execute(run, parameters)
        if not isinstance(data, dict):
            raise ValueError("Operation data must be an object")
        execution["status"] = "ok"
        execution["result"] = data
        execution["runtime"] = operation.runtime_identity()
    except (RegistryRefusal, ValueError, TypeError, KeyError) as exc:
        code = exc.code if isinstance(exc, RegistryRefusal) else "invalid_operation"
        execution["refusal"] = {
            "status": "refused",
            "code": code,
            "message": str(exc),
            "authorizes_execution": False,
        }
    return seal(execution)
