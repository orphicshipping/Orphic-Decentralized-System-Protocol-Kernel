# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GSC raster request and result checks.

Adapted from the pilot src/ciw/rs_operations.py. This module does not import
GDAL or rasterio and does not execute the external worker. The worker checkout
is the pin in examples/spatial/rs-provider-pin.json. A read-only clone of that
repository was refused by GitHub.
"""

from __future__ import annotations

import json
import math
import re
from typing import Any

from odsp.canonical import digest_of

PROVIDER = "GSC.RS"
PIN_REPOSITORY = "giasonpooni/Geospatial-Systems-Compiler"
PIN_REVISION = "056dd42cce3131d772273aa41ad232e79ac3e729"
PIN_SOURCE_ROOT = "tools/ciw-rs"
OPERATIONS = ("rs.scene.inspect.v1", "rs.index.ndvi.v1")
NDVI_FORMULA = "(scaled_nir-scaled_red)/(scaled_nir+scaled_red)"
# Exact failure from `git ls-remote https://github.com/giasonpooni/Geospatial-Systems-Compiler.git`.
WORKER_BLOCKED = (
    "remote: Repository not found. fatal: repository "
    "'https://github.com/giasonpooni/Geospatial-Systems-Compiler.git/' not found"
)
ROOMS = frozenset({"PAYLOAD", "TRADEWIND", "LANDSHARK"})
ENTITY_KINDS = frozenset({"organization", "site", "shipment"})


class RsRefusal(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _need(value: bool, code: str, message: str) -> None:
    if not value:
        raise RsRefusal(code, message)


def validate_pin(pin: dict[str, Any]) -> dict[str, Any]:
    _need(pin.get("repository") == PIN_REPOSITORY, "rs_binding_mismatch", "RS pin repository differs")
    _need(pin.get("revision") == PIN_REVISION, "rs_binding_mismatch", "RS pin revision differs")
    _need(pin.get("source_root") == PIN_SOURCE_ROOT, "rs_binding_mismatch", "RS pin source root differs")
    _need(tuple(pin.get("operations", ())) == OPERATIONS, "rs_operation_unavailable", "RS pin operations differ")
    _need(pin.get("admission") == "not_performed" and pin.get("release") == "not_performed", "rs_authority_escalation", "An RS pin grants no admission")
    return {"repository": PIN_REPOSITORY, "revision": PIN_REVISION, "worker": "blocked", "error": WORKER_BLOCKED}


def validate_request(operation_id: str, parameters: dict[str, Any]) -> None:
    _need(operation_id in OPERATIONS, "rs_operation_unavailable", "Select a declared specialist operation")
    request = parameters.get("request")
    _need(isinstance(request, dict), "invalid_request", "RS request must be an object")
    entity = request.get("entity")
    _need(isinstance(entity, dict), "person_yield", "An industrial entity is required")
    _need(entity.get("kind") in ENTITY_KINDS, "person_yield", "Only industrial entities are supported")
    _need(request.get("room") in ROOMS, "unknown_room", "Select an established room")
    window = request.get("window")
    _need(
        isinstance(window, list)
        and len(window) == 4
        and all(type(value) is int and 0 <= value <= 40000 for value in window)
        and window[2] > 0
        and window[3] > 0
        and window[2] * window[3] <= 4096,
        "invalid_pixel_window",
        "Declare one bounded integer pixel window",
    )
    _need(request.get("quality") in ("declared_mask", "none"), "unknown_mask_policy", "Select a mask policy")


def validate_specialist_result(result: dict[str, Any]) -> dict[str, Any]:
    """Check a retained specialist result. This does not recompute pixels."""
    _need(result.get("schema") == "gsc.rs-result.v1", "rs_output_invalid", "Not a GSC RS result")
    _need(result.get("operation_id") in OPERATIONS, "rs_operation_unavailable", "Unknown RS operation")
    _need(result.get("state_admission") == "not_performed", "rs_authority_escalation", "RS result grants no admission")
    _need(result.get("verification_status") == "not_verified", "rs_authority_escalation", "RS result is not a verification")
    _need(
        re.fullmatch(r"gsc-rs-[0-9a-f]{32}", str(result.get("provider_execution_id"))) is not None,
        "rs_binding_mismatch",
        "Require a separate specialist occurrence",
    )
    grid = result.get("grid")
    _need(isinstance(grid, dict), "rs_output_invalid", "Missing grid")
    _need(digest_of(grid) == result.get("grid_ref"), "rs_binding_mismatch", "Grid reference mismatch")
    _need(
        isinstance(grid.get("crs"), str) and re.fullmatch(r"EPSG:32[67](?:0[1-9]|[1-5][0-9]|60)", grid["crs"]) is not None,
        "rs_output_invalid",
        "Unsupported declared grid basis",
    )
    source = result.get("source") or {}
    _need(source.get("yield_class") in ("infrastructure", "land_cover"), "person_yield", "Source yield must stay industrial")
    index = result.get("index")
    if result["operation_id"] == "rs.scene.inspect.v1":
        _need(index is None, "rs_output_invalid", "Inspection cannot claim numerical NDVI execution")
        return {"operation_id": result["operation_id"], "executed_worker": False}
    _need(isinstance(index, dict), "rs_output_invalid", "NDVI result is missing its index")
    _need(index.get("formula") == NDVI_FORMULA and index.get("quantity") == "ndvi" and index.get("clamped") is False, "rs_output_invalid", "Unknown numerical representation")
    values = index.get("values")
    _need(isinstance(values, list), "rs_output_invalid", "NDVI values must be a list")
    count = sum(value is not None for value in values)
    _need(index.get("valid_count") == count, "rs_output_invalid", "Missingness and status disagree")
    if count:
        finite = [float(value) for value in values if value is not None and math.isfinite(float(value))]
        _need(abs(sum(finite) / count - float(index["mean"])) <= 1e-12, "rs_output_invalid", "NDVI mean does not match the retained values")
    return {
        "operation_id": result["operation_id"],
        "crs": grid["crs"],
        "valid_count": count,
        "mean": index.get("mean"),
        "formula": NDVI_FORMULA,
        "pin_revision": PIN_REVISION,
        "executed_worker": False,
        "worker_blocked": WORKER_BLOCKED,
    }


def load_contract_result(raw: bytes) -> dict[str, Any]:
    result = json.loads(raw.decode("utf-8"))
    return validate_specialist_result(result)
