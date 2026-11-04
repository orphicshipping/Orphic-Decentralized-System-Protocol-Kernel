# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Declarative instrument admission. The facade does not branch per instrument."""

from __future__ import annotations

from typing import Any

from odsp.instruments.band_index import INSTRUMENT_ID as BAND_ID
from odsp.instruments.cloud_qa import INSTRUMENT_ID as CLOUD_ID
from odsp.instruments.control_reconcile import INSTRUMENT_ID as RECONCILE_ID
from odsp.instruments.covariance import INSTRUMENT_ID as COVARIANCE_ID
from odsp.instruments.covariance import RESULT_SCHEMA
from odsp.instruments.crs_reproject import INSTRUMENT_ID as REPROJECT_ID
from odsp.instruments.epoch_change import INSTRUMENT_ID as EPOCH_ID
from odsp.instruments.logistics_records import CONTRACT as LOGISTICS_CONTRACT
from odsp.instruments.logistics_records import INSTRUMENT_ID as LOGISTICS_ID
from odsp.instruments.scene_control import INSTRUMENT_ID as SCENE_ID
from odsp.pins import pin_index
from odsp.refusals import INVALID_ARGUMENT, MISSING_GRANT, WORKER_FAILED, Refusal

_EXACT = {
    REPROJECT_ID: {"target_crs": "EPSG:3857"},
    RECONCILE_ID: {"confidence": "0.95"},
    EPOCH_ID: {"confidence": "0.95"},
    BAND_ID: {"index": "ndvi"},
    CLOUD_ID: {"qa": "bounds"},
    SCENE_ID: {"bind": "retained"},
    LOGISTICS_ID: {"read": "fixture"},
}
_PAIRS = {
    RECONCILE_ID: ("survey", "control", "survey_digest", "control_digest"),
    SCENE_ID: ("raster", "gnss", "raster_digest", "gnss_digest"),
    EPOCH_ID: ("before", "after", "before_digest", "after_digest"),
}
_DECLARED = {
    EPOCH_ID: {
        "schema": "odsp.epoch_change_result.v1",
        "fields": frozenset(
            {
                "schema",
                "instrument_id",
                "needs_review",
                "crs",
                "before_digest",
                "after_digest",
                "aggregate_chi_square",
                "aggregate_critical",
                "points",
            }
        ),
    },
    BAND_ID: {
        "schema": "odsp.band_index_result.v1",
        "fields": frozenset({"schema", "instrument_id", "needs_review", "index", "input_digest", "values", "mean"}),
    },
    CLOUD_ID: {
        "schema": "odsp.cloud_qa_result.v1",
        "fields": frozenset(
            {"schema", "instrument_id", "needs_review", "input_digest", "count", "min_m", "max_m", "density_per_m3"}
        ),
    },
    SCENE_ID: {
        "schema": "odsp.scene_control_result.v1",
        "fields": frozenset(
            {"schema", "instrument_id", "needs_review", "raster_digest", "gnss_digest", "fused", "actuation"}
        ),
    },
    LOGISTICS_ID: {
        "schema": "odsp.logistics_records_result.v1",
        "fields": frozenset(
            {
                "schema",
                "instrument_id",
                "needs_review",
                "input_digest",
                "adapter_contract_commit",
                "source_kind",
                "synthetic",
                "live_endpoint",
                "authorizes_execution",
                "record_count",
            }
        ),
    },
}


def admit_parameters(instrument_id: str, parameters: Any) -> dict[str, Any]:
    if not isinstance(parameters, dict):
        raise Refusal(INVALID_ARGUMENT, "parameters are not the pinned selector.")
    if instrument_id == COVARIANCE_ID:
        if set(parameters) != {"model"} or parameters["model"] not in pin_index()[instrument_id].models:
            raise Refusal(INVALID_ARGUMENT, "model is not pinned.")
        return {"model": parameters["model"]}
    expected = _EXACT.get(instrument_id)
    if expected is None:
        raise Refusal(MISSING_GRANT, "The bound principal does not hold that instrument.")
    if parameters != expected:
        raise Refusal(INVALID_ARGUMENT, "parameters are not the pinned selector.")
    return dict(expected)


def build_job(body: dict[str, Any], captures: list[dict[str, Any]]) -> dict[str, Any]:
    pair = _PAIRS.get(body["instrument_id"])
    if pair is None:
        return {
            "instrument_id": body["instrument_id"],
            "parameters": body["parameters"],
            "capture": captures[0],
            "input_digest": body["evidence_ids"][0],
        }
    left, right, left_digest, right_digest = pair
    return {
        "instrument_id": body["instrument_id"],
        "parameters": body["parameters"],
        left: captures[0],
        right: captures[1],
        left_digest: body["evidence_ids"][0],
        right_digest: body["evidence_ids"][1],
    }


def accept_result(produced: dict[str, Any], *, body: dict[str, Any], captures: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(produced, dict) or produced.get("instrument_id") != body["instrument_id"]:
        raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
    instrument_id = body["instrument_id"]
    if instrument_id == COVARIANCE_ID:
        return _accept_covariance(produced, body, captures[0])
    if instrument_id == REPROJECT_ID:
        return _accept_reproject(produced, body, captures[0])
    if instrument_id == RECONCILE_ID:
        return _accept_reconcile(produced, body, captures)
    declared = _DECLARED.get(instrument_id)
    if declared is None:
        raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
    return _accept_declared(produced, body, declared)


def _refuse() -> Refusal:
    return Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")


def _accept_declared(produced: dict[str, Any], body: dict[str, Any], declared: dict[str, Any]) -> dict[str, Any]:
    if set(produced) != declared["fields"] or produced.get("schema") != declared["schema"] or produced.get("needs_review") is not True:
        raise _refuse()
    instrument_id = body["instrument_id"]
    evidence = body["evidence_ids"]
    if instrument_id == EPOCH_ID:
        points = produced.get("points")
        if (
            produced.get("before_digest") != evidence[0]
            or produced.get("after_digest") != evidence[1]
            or not isinstance(points, list)
            or not points
            or any(not isinstance(point, dict) or "chi_square" not in point for point in points)
        ):
            raise _refuse()
        if abs(sum(float(point["chi_square"]) for point in points) - float(produced["aggregate_chi_square"])) > 1e-9:
            raise _refuse()
    elif instrument_id == BAND_ID:
        values = produced.get("values")
        if produced.get("index") != "ndvi" or produced.get("input_digest") != evidence[0] or not isinstance(values, list) or not values:
            raise _refuse()
        if abs(sum(float(value) for value in values) / len(values) - float(produced["mean"])) > 1e-9:
            raise _refuse()
    elif instrument_id == LOGISTICS_ID:
        if (
            produced.get("input_digest") != evidence[0]
            or produced.get("authorizes_execution") is not False
            or produced.get("live_endpoint") is not False
            or produced.get("synthetic") is not True
            or produced.get("adapter_contract_commit") != LOGISTICS_CONTRACT
            or type(produced.get("record_count")) is not int
            or produced["record_count"] < 0
        ):
            raise _refuse()
    elif instrument_id == CLOUD_ID:
        if (
            produced.get("input_digest") != evidence[0]
            or type(produced.get("count")) is not int
            or produced["count"] < 0
            or not isinstance(produced.get("min_m"), list)
            or len(produced["min_m"]) != 3
            or not isinstance(produced.get("max_m"), list)
            or len(produced["max_m"]) != 3
        ):
            raise _refuse()
    elif produced.get("fused") is not False or produced.get("actuation") != "not_permitted":
        raise _refuse()
    elif produced.get("raster_digest") != evidence[0] or produced.get("gnss_digest") != evidence[1]:
        raise _refuse()
    return produced


def _accept_covariance(produced: dict[str, Any], body: dict[str, Any], capture: dict[str, Any]) -> dict[str, Any]:
    expected = {"schema", "instrument_id", "model", "input_digest", "stations"}
    if set(produced) != expected or produced["schema"] != RESULT_SCHEMA:
        raise _refuse()
    if produced["model"] != body["parameters"]["model"] or produced["input_digest"] != body["evidence_ids"][0]:
        raise _refuse()
    stations = produced["stations"]
    if not isinstance(stations, list) or len(stations) != len(capture["stations"]):
        raise _refuse()
    if [station.get("station_id") for station in stations] != [station["station_id"] for station in capture["stations"]]:
        raise _refuse()
    for station in stations:
        if not isinstance(station, dict) or set(station) != {"station_id", "mean_m", "covariance_m2"}:
            raise _refuse()
        if not isinstance(station["mean_m"], list) or len(station["mean_m"]) != 3:
            raise _refuse()
    return produced


def _accept_reproject(produced: dict[str, Any], body: dict[str, Any], capture: dict[str, Any]) -> dict[str, Any]:
    required = {
        "schema",
        "instrument_id",
        "source_crs",
        "target_crs",
        "pyproj_version",
        "proj_version",
        "proj_network",
        "input_digest",
        "points",
    }
    if set(produced) != required or produced["schema"] != "odsp.reproject_result.v1":
        raise _refuse()
    if produced["input_digest"] != body["evidence_ids"][0] or produced["proj_network"] != "OFF":
        raise _refuse()
    if produced["target_crs"] != "EPSG:3857" or produced["source_crs"] != "EPSG:4326":
        raise _refuse()
    points = produced["points"]
    if [point.get("point_id") for point in points] != [point["point_id"] for point in capture["points"]]:
        raise _refuse()
    return produced


def _accept_reconcile(produced: dict[str, Any], body: dict[str, Any], captures: list[dict[str, Any]]) -> dict[str, Any]:
    required = {
        "schema",
        "instrument_id",
        "needs_review",
        "confidence",
        "critical_value",
        "critical_value_source",
        "reconciliation",
        "crs",
        "survey_digest",
        "control_digest",
        "points",
        "aggregate_chi_square",
        "aggregate_degrees_of_freedom",
        "aggregate_critical",
    }
    reconciliation = produced.get("reconciliation")
    if (
        set(produced) != required
        or produced.get("needs_review") is not True
        or not isinstance(reconciliation, dict)
        or reconciliation.get("status") != "held"
        or reconciliation.get("reconciled_points_m") is not None
    ):
        raise _refuse()
    if produced["survey_digest"] != body["evidence_ids"][0] or produced["control_digest"] != body["evidence_ids"][1]:
        raise _refuse()
    if [point.get("point_id") for point in produced["points"]] != [point["point_id"] for point in captures[0]["points"]]:
        raise _refuse()
    return produced
