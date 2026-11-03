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
_EPOCH = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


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
    return validate_capture(payload)


def validate_gnss_rtk(payload: Any) -> dict[str, Any]:
    _reject_person_keys(payload)
    if not isinstance(payload, dict):
        raise CaptureRejected("capture is not an object")
    allowed = {
        "schema",
        "capture_type",
        "source_identity",
        "subject_class",
        "crs",
        "epoch",
        "points",
    }
    if set(payload) != allowed:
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
    if crs not in {"EPSG:4326", "EPSG:3857"}:
        raise CaptureRejected("CRS is not a pinned grid-free code")
    if not isinstance(epoch, str) or not _EPOCH.fullmatch(epoch):
        raise CaptureRejected("epoch is not UTC RFC3339")
    points = payload["points"]
    if not isinstance(points, list) or not 1 <= len(points) <= 32:
        raise CaptureRejected("point count is outside 1..32")
    cleaned = []
    seen: set[str] = set()
    for point in points:
        cleaned.append(_point(point, crs, seen))
    return {
        "schema": GNSS_SCHEMA,
        "capture_type": GNSS_TYPE,
        "source_identity": source,
        "subject_class": subject,
        "crs": crs,
        "epoch": epoch,
        "points": cleaned,
    }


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


def _reject_person_keys(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.strip().lower() in PERSON_KEYS:
                raise Refusal(PERSON_SUBJECT_FORBIDDEN, "Person-identifying subject fields are refused.")
            _reject_person_keys(item)
    elif isinstance(value, list):
        for item in value:
            _reject_person_keys(item)
