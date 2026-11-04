# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Retained capture shapes. Person-identifying subjects are refused."""

from __future__ import annotations

import math
import re
from typing import Any

from odsp.instruments.covariance import validate_capture
from odsp.refusals import DOMAIN_FORBIDDEN, PERSON_SUBJECT_FORBIDDEN, Refusal
from odsp.screening import PERSON_KEYS

GNSS_SCHEMA = "odsp.gnss_rtk_capture.v1"
GNSS_TYPE = "geo.gnss_rtk"
SUBJECT_CLASSES = frozenset({"place", "asset", "infrastructure", "imagery"})
FIX_QUALITIES = frozenset({"fixed", "float", "dgps", "autonomous", "control"})
_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_CRS = re.compile(r"^EPSG:[1-9][0-9]{3,5}$")
_UTM = re.compile(r"^EPSG:32[67](?:0[1-9]|[1-5][0-9]|60)$")
_EPOCH = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_GNSS_REQUIRED = frozenset({"schema", "capture_type", "source_identity", "subject_class", "crs", "epoch", "points"})
_GNSS_OPTIONAL = frozenset({"crs_declaration", "pdop", "hdop", "satellite_count", "baseline_m"})


class CaptureRejected(ValueError):
    pass


_CLOSED_DOMAINS = frozenset({"finance", "trade", "odrp", "actuation"})


def validate_observation(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict):
        capture_type = payload.get("capture_type")
        domain = payload.get("domain")
        if isinstance(capture_type, str) and capture_type.split(".", 1)[0] in _CLOSED_DOMAINS:
            raise Refusal(DOMAIN_FORBIDDEN, "That domain is not on the internal surface.")
        if isinstance(domain, str) and domain.strip().lower() in _CLOSED_DOMAINS:
            raise Refusal(DOMAIN_FORBIDDEN, "That domain is not on the internal surface.")
    if isinstance(payload, dict) and payload.get("capture_type") == GNSS_TYPE:
        return validate_gnss_rtk(payload)
    if isinstance(payload, dict) and payload.get("capture_type") == "geo.raster":
        return validate_raster(payload)
    if isinstance(payload, dict) and payload.get("capture_type") == "geo.point_cloud":
        return validate_point_cloud(payload)
    return validate_capture(payload)


def gnss_crs_allowed(crs: str) -> bool:
    return crs in {"EPSG:4326", "EPSG:3857", "LOCAL:ENU"} or _UTM.fullmatch(crs) is not None


def _crs_declaration(value: Any) -> dict[str, Any]:
    """Pilot spatial_requests._crs, bound to content-addressed definition refs."""
    required = {"id", "definition_ref", "datum_ref", "axis_order", "coordinate_epoch"}
    if not isinstance(value, dict) or set(value) != required:
        raise CaptureRejected("CRS declaration is incomplete")
    if not isinstance(value["id"], str) or not value["id"].strip():
        raise CaptureRejected("CRS declaration is incomplete")
    for name in ("definition_ref", "datum_ref"):
        if not isinstance(value[name], str) or _DIGEST.fullmatch(value[name]) is None:
            raise CaptureRejected("CRS definition is not a content digest")
    axes = value["axis_order"]
    if not isinstance(axes, list) or not 2 <= len(axes) <= 3 or len(set(axes)) != len(axes):
        raise CaptureRejected("CRS axis order is not two or three unique axes")
    if any(not isinstance(axis, str) or not axis.strip() for axis in axes):
        raise CaptureRejected("CRS axis order is not two or three unique axes")
    epoch = value["coordinate_epoch"]
    if epoch is not None and (isinstance(epoch, bool) or not isinstance(epoch, (int, float)) or not math.isfinite(float(epoch))):
        raise CaptureRejected("CRS coordinate epoch is not finite or null")
    return value


def validate_gnss_rtk(payload: Any) -> dict[str, Any]:
    _reject_person_keys(payload)
    if not isinstance(payload, dict):
        raise CaptureRejected("capture is not an object")
    fields = set(payload)
    if not _GNSS_REQUIRED <= fields or fields - _GNSS_REQUIRED - _GNSS_OPTIONAL:
        raise CaptureRejected("GNSS capture fields are not the pinned set")
    if payload["schema"] != GNSS_SCHEMA or payload["capture_type"] != GNSS_TYPE:
        raise CaptureRejected("capture type is not geo.gnss_rtk")
    source = payload["source_identity"]
    subject = payload["subject_class"]
    crs = payload["crs"]
    epoch = payload["epoch"]
    if not isinstance(source, str) or not _TOKEN.fullmatch(source):
        raise CaptureRejected("source identity is not an asset token")
    if subject not in SUBJECT_CLASSES:
        raise Refusal(PERSON_SUBJECT_FORBIDDEN, "The subject is not a place, asset, infrastructure, or imagery.")
    if not isinstance(crs, str) or not gnss_crs_allowed(crs):
        raise CaptureRejected("CRS is not a pinned code")
    if "crs_declaration" in payload:
        _crs_declaration(payload["crs_declaration"])
    for name in ("pdop", "hdop", "baseline_m"):
        if name in payload:
            _num(payload[name])
            if payload[name] < 0:
                raise CaptureRejected(f"{name} is negative")
    if "satellite_count" in payload and (isinstance(payload["satellite_count"], bool) or not isinstance(payload["satellite_count"], int) or payload["satellite_count"] < 0):
        raise CaptureRejected("satellite_count is not a count")
    if not isinstance(epoch, str) or not _EPOCH.fullmatch(epoch):
        raise CaptureRejected("epoch is not UTC RFC3339")
    points = payload["points"]
    if not isinstance(points, list) or not 1 <= len(points) <= 32:
        raise CaptureRejected("point count is outside 1..32")
    cleaned = []
    seen: set[str] = set()
    for point in points:
        cleaned.append(_point(point, crs, seen))
    result: dict[str, Any] = {
        "schema": GNSS_SCHEMA,
        "capture_type": GNSS_TYPE,
        "source_identity": source,
        "subject_class": subject,
        "crs": crs,
        "epoch": epoch,
        "points": cleaned,
    }
    if "crs_declaration" in payload:
        result["crs_declaration"] = _crs_declaration(payload["crs_declaration"])
    for name in ("pdop", "hdop", "baseline_m"):
        if name in payload:
            result[name] = _num(payload[name])
    if "satellite_count" in payload:
        result["satellite_count"] = payload["satellite_count"]
    return result


def _point(point: Any, crs: str, seen: set[str]) -> dict[str, Any]:
    _reject_person_keys(point)
    if not isinstance(point, dict) or set(point) != {"point_id", "fix", "coordinates", "covariance_enu_m2"}:
        raise CaptureRejected("point fields are not the GNSS set")
    point_id = point["point_id"]
    fix = point["fix"]
    if not isinstance(point_id, str) or not _TOKEN.fullmatch(point_id) or point_id in seen:
        raise CaptureRejected("point id is not a unique token")
    seen.add(point_id)
    if fix not in FIX_QUALITIES:
        raise CaptureRejected("fix quality is not pinned")
    coordinates = _coordinates(point["coordinates"], crs)
    return {
        "point_id": point_id,
        "fix": fix,
        "coordinates": coordinates,
        "covariance_enu_m2": _matrix(point["covariance_enu_m2"]),
    }


def _coordinates(value: Any, crs: str) -> list[float]:
    if not isinstance(value, list) or len(value) != 3:
        raise CaptureRejected("coordinates are not a 3-vector")
    lon_or_e, lat_or_n, height = (_num(item) for item in value)
    if crs == "EPSG:4326":
        if not -180.0 <= lon_or_e <= 180.0 or not -85.0 <= lat_or_n <= 85.0:
            raise CaptureRejected("geographic position is outside the pinned Web Mercator domain")
    return [lon_or_e, lat_or_n, height]


def _num(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CaptureRejected("coordinate is not a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise CaptureRejected("coordinate is not finite")
    return number


def _matrix(value: Any) -> list[list[float]]:
    if not isinstance(value, list) or len(value) != 3:
        raise CaptureRejected("covariance rank is not 3")
    matrix: list[list[float]] = []
    for row in value:
        if not isinstance(row, list) or len(row) != 3:
            raise CaptureRejected("covariance rank is not 3")
        matrix.append([_num(item) for item in row])
    for i in range(3):
        if matrix[i][i] < 0:
            raise CaptureRejected("variance is negative")
        for j in range(3):
            if matrix[i][j] != matrix[j][i]:
                raise CaptureRejected("covariance is not symmetric")
    return matrix


def validate_raster(payload: Any) -> dict[str, Any]:
    _reject_person_keys(payload)
    required = {"schema", "capture_type", "source_identity", "subject_class", "crs", "epoch", "sensor", "red", "nir"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise CaptureRejected("raster fields are not the pinned set")
    if payload["schema"] != "odsp.raster_capture.v1" or payload["capture_type"] != "geo.raster":
        raise CaptureRejected("capture type is not geo.raster")
    if payload["subject_class"] not in SUBJECT_CLASSES:
        raise Refusal(PERSON_SUBJECT_FORBIDDEN, "The subject is not a place, asset, infrastructure, or imagery.")
    if not gnss_crs_allowed(payload["crs"]):
        raise CaptureRejected("CRS is not a pinned code")
    red = _band(payload["red"])
    nir = _band(payload["nir"])
    if len(red) != len(nir):
        raise CaptureRejected("bands must be the same length")
    return {
        "schema": "odsp.raster_capture.v1",
        "capture_type": "geo.raster",
        "source_identity": payload["source_identity"],
        "subject_class": payload["subject_class"],
        "crs": payload["crs"],
        "epoch": payload["epoch"],
        "sensor": payload["sensor"],
        "red": red,
        "nir": nir,
    }


def validate_point_cloud(payload: Any) -> dict[str, Any]:
    _reject_person_keys(payload)
    required = {"schema", "capture_type", "source_identity", "subject_class", "crs", "epoch", "points"}
    if not isinstance(payload, dict) or set(payload) != required:
        raise CaptureRejected("point cloud fields are not the pinned set")
    if payload["schema"] != "odsp.point_cloud.v1" or payload["capture_type"] != "geo.point_cloud":
        raise CaptureRejected("capture type is not geo.point_cloud")
    if payload["subject_class"] not in SUBJECT_CLASSES:
        raise Refusal(PERSON_SUBJECT_FORBIDDEN, "The subject is not a place, asset, infrastructure, or imagery.")
    points = payload["points"]
    if not isinstance(points, list) or not points or len(points) > 4096:
        raise CaptureRejected("point count is outside 1..4096")
    cleaned = []
    for point in points:
        if not isinstance(point, list) or len(point) != 3:
            raise CaptureRejected("a point is not an xyz triple")
        cleaned.append([_num(item) for item in point])
    return {
        "schema": "odsp.point_cloud.v1",
        "capture_type": "geo.point_cloud",
        "source_identity": payload["source_identity"],
        "subject_class": payload["subject_class"],
        "crs": payload["crs"],
        "epoch": payload["epoch"],
        "points": cleaned,
    }


def _band(value: Any) -> list[float]:
    if not isinstance(value, list) or not value or len(value) > 4096:
        raise CaptureRejected("band length is outside 1..4096")
    return [_num(item) for item in value]


def _reject_person_keys(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.strip().lower() in PERSON_KEYS:
                raise Refusal(PERSON_SUBJECT_FORBIDDEN, "Person-identifying subject fields are refused.")
            _reject_person_keys(item)
    elif isinstance(value, list):
        for item in value:
            _reject_person_keys(item)
