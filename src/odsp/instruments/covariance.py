# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pinned instrument physical.covariance_propagate@1.0.1.

Internal pin. This file was not extracted from the pilot corpus. The pilot
repository was not readable from the build environment. `scale_half` is a
deterministic verification model (H = 0.5 I), not a pilot calibration.

When executed as a script inside the companion chroot it reads /app/job.json
and writes one canonical JSON result to stdout. The host kernel copies this
file in by its package path and checks the pin hash before the copy.
"""

from __future__ import annotations

import json
import math
import sys
from typing import Any

try:
    from odsp.canonical import canonical_bytes, digest_of
except ImportError:  # companion is started with python -I, so load the copied encoder by its fixed path
    import importlib.util

    _spec = importlib.util.spec_from_file_location("canonical", "/app/canonical.py")
    if _spec is None or _spec.loader is None:
        raise
    _canonical = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_canonical)
    canonical_bytes = _canonical.canonical_bytes
    digest_of = _canonical.digest_of

INSTRUMENT_ID = "physical.covariance_propagate@1.0.1"
CAPTURE_SCHEMA = "odsp.geographic_capture.v1"
CAPTURE_TYPE = "geo.metrology"
RESULT_SCHEMA = "odsp.result.v1"
MODELS = {"identity": 1.0, "scale_half": 0.5}

_SOURCE_ID = __import__("re").compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_CRS = __import__("re").compile(r"^EPSG:[1-9][0-9]{3,5}$")
_EPOCH = __import__("re").compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")


class CaptureRejected(ValueError):
    pass


def _num(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CaptureRejected("coordinate is not a finite number")
    number = float(value)
    if not math.isfinite(number):
        raise CaptureRejected("coordinate is not finite")
    return number


def _vector(value: Any) -> list[float]:
    if not isinstance(value, list) or len(value) != 3:
        raise CaptureRejected("vector rank is not 3")
    return [_num(item) for item in value]


def _covariance(value: Any) -> list[list[float]]:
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


def validate_capture(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise CaptureRejected("capture is not an object")
    allowed = {"schema", "capture_type", "source_identity", "crs", "epoch", "stations"}
    if set(payload) != allowed:
        raise CaptureRejected("capture fields are not the geographic metrology set")
    if payload["schema"] != CAPTURE_SCHEMA or payload["capture_type"] != CAPTURE_TYPE:
        raise CaptureRejected("capture type is not geo.metrology")
    source = payload["source_identity"]
    crs = payload["crs"]
    epoch = payload["epoch"]
    if not isinstance(source, str) or not _SOURCE_ID.fullmatch(source):
        raise CaptureRejected("source identity is not a host token")
    if not isinstance(crs, str) or not _CRS.fullmatch(crs):
        raise CaptureRejected("CRS is not an EPSG code")
    if not isinstance(epoch, str) or not _EPOCH.fullmatch(epoch):
        raise CaptureRejected("epoch is not UTC RFC3339")
    stations = payload["stations"]
    if not isinstance(stations, list) or not 1 <= len(stations) <= 32:
        raise CaptureRejected("station count is outside 1..32")
    seen: set[str] = set()
    cleaned: list[dict[str, Any]] = []
    for station in stations:
        if not isinstance(station, dict) or set(station) != {"station_id", "mean_m", "covariance_m2"}:
            raise CaptureRejected("station fields are not the metrology set")
        station_id = station["station_id"]
        if not isinstance(station_id, str) or not _SOURCE_ID.fullmatch(station_id) or station_id in seen:
            raise CaptureRejected("station id is not a unique host token")
        seen.add(station_id)
        cleaned.append(
            {
                "station_id": station_id,
                "mean_m": _vector(station["mean_m"]),
                "covariance_m2": _covariance(station["covariance_m2"]),
            }
        )
    return {
        "schema": CAPTURE_SCHEMA,
        "capture_type": CAPTURE_TYPE,
        "source_identity": source,
        "crs": crs,
        "epoch": epoch,
        "stations": cleaned,
    }


def _matmul(left: list[list[float]], right: list[list[float]]) -> list[list[float]]:
    return [
        [sum(left[i][k] * right[k][j] for k in range(3)) for j in range(3)]
        for i in range(3)
    ]


def _scale(factor: float) -> list[list[float]]:
    return [[factor if i == j else 0.0 for j in range(3)] for i in range(3)]


def propagate(job: dict[str, Any]) -> dict[str, Any]:
    if set(job) != {"instrument_id", "parameters", "capture", "input_digest"}:
        raise CaptureRejected("job fields are not the pinned set")
    if job["instrument_id"] != INSTRUMENT_ID:
        raise CaptureRejected("instrument id does not match the pin")
    parameters = job["parameters"]
    if not isinstance(parameters, dict) or set(parameters) != {"model"}:
        raise CaptureRejected("parameters are not the pinned model selector")
    model = parameters["model"]
    if model not in MODELS:
        raise CaptureRejected("model is not pinned")
    capture = validate_capture(job["capture"])
    input_digest = job["input_digest"]
    if input_digest != digest_of(capture):
        raise CaptureRejected("input digest does not match the capture")
    factor = MODELS[model]
    gain = _scale(factor)
    stations = []
    for station in capture["stations"]:
        mean = station["mean_m"]
        cov = station["covariance_m2"]
        # y = H x, P' = H P H^T with H = factor * I.
        propagated_mean = [factor * value for value in mean]
        propagated = _matmul(_matmul(gain, cov), gain)
        stations.append(
            {
                "station_id": station["station_id"],
                "mean_m": propagated_mean,
                "covariance_m2": propagated,
            }
        )
    return {
        "schema": RESULT_SCHEMA,
        "instrument_id": INSTRUMENT_ID,
        "model": model,
        "input_digest": input_digest,
        "stations": stations,
    }


def main() -> int:
    try:
        job = json.loads(open("/app/job.json", encoding="utf-8").read())
        if not isinstance(job, dict):
            raise CaptureRejected("job is not an object")
        result = propagate(job)
    except (OSError, json.JSONDecodeError, CaptureRejected):
        sys.stdout.write(json.dumps({"ok": False, "origin": "instrument", "detail": "invalid_job"}))
        return 1
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
