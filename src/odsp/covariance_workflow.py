# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retained covariance source checks. Adapted from the pilot covariance_workflow.py.

JSPT is not executed. A saved record never supplies executable code.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from odsp.propagated import first_order_covariance

JSPT_OPERATION = "jspt.covariance-propagate.v1"
JSPT_REPOSITORY = "orphicsystems/Notations-Sensitivity-Testbed"
JSPT_REVISION = "d910f5a1d7f6dd5f2dd87dfca66990f714f97b18"
JSPT_PREVIOUS_REPOSITORY = "atomtrapping/Notations-Sensitivity-Testbed"
MAP_FIELDS = {"jacobian", "output_quantity_ids", "output_units", "output_frame", "output_reference_values", "map_kind"}
PARAMETER_FIELDS = MAP_FIELDS | {"source_result_id", "source_artifact", "source_covariance"}


def result_covariance(result: dict[str, Any], name: str) -> dict[str, Any]:
    if not isinstance(name, str):
        raise ValueError("A covariance source needs an artifact name")
    data = result["data"]
    if result.get("operation_id") == "fsrt.tank-reconstruct.v2":
        artifact = data.get("covariance_artifacts", {}).get(name)
    elif result.get("operation_id") == JSPT_OPERATION and name == "output_covariance":
        artifact = data.get(name)
    else:
        artifact = None
    if not isinstance(artifact, dict):
        raise ValueError("The selected result has no supported covariance artifact with that name")
    return deepcopy(artifact)


def operation_inputs(parameters: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(parameters, dict) or set(parameters) != PARAMETER_FIELDS:
        raise ValueError("Covariance parameters require one retained source and an explicit ordered map")
    return {"covariance": deepcopy(parameters["source_covariance"]), **{key: deepcopy(parameters[key]) for key in MAP_FIELDS}}


def validate_source_link(parameters: dict[str, Any], results: dict[str, Any]) -> None:
    operation_inputs(parameters)
    source = results.get(parameters["source_result_id"])
    if source is None:
        raise ValueError("Covariance source result is not retained in this investigation")
    if parameters["source_covariance"] != result_covariance(source, parameters["source_artifact"]):
        raise ValueError("Covariance source artifact differs from its retained result")


def execute_covariance(parameters: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(parameters, dict) or "jacobian" not in parameters:
        raise ValueError("Covariance execution needs a declared Jacobian and covariance")
    matrix = parameters.get("covariance", parameters.get("source_covariance"))
    if isinstance(matrix, dict):
        matrix = matrix.get("matrix")
    if not isinstance(matrix, list):
        raise ValueError("Covariance execution needs a declared Jacobian and covariance")
    propagated = first_order_covariance(parameters["jacobian"], matrix)
    return {
        "operation_id": JSPT_OPERATION,
        "repository": JSPT_REPOSITORY,
        "previous_repository": JSPT_PREVIOUS_REPOSITORY,
        "revision": JSPT_REVISION,
        "matrix": propagated,
        "authorizes_execution": False,
    }
