# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""BIM clearance inspection. Adapted from the pilot metrology_clearance.inspection.

The native worker is not executed. Inspection grants no physical qualification.
"""
from __future__ import annotations

import base64
import json
import math
import re
from hashlib import sha256

SCHEMA = "ciw.metrology-inspection.v1"
PROFILE = "bim-clearance.v1"
MAX_BYTES = 48 * 1024
AUTHORITY = {
    "physical_qualification": "not_established",
    "calibration_authenticity": "not_established",
    "state_admission": "not_performed",
    "actuation": "not_permitted",
    "independent_numerical_verification": "not_performed",
}
RCI_CLONE_ERROR = (
    "remote: Repository not found. fatal: repository "
    "'https://github.com/atomtrapping/Notations-Metrology-Adapter.git/' not found"
)


def keys(value, expected):
    if type(value) is not dict or set(value) != set(expected):
        raise ValueError("Unexpected or missing fields")


def parse(raw):
    if type(raw) is not bytes:
        raise ValueError("Inspection must be bytes")
    value = json.loads(raw.decode("utf-8"))
    if type(value) is not dict:
        raise ValueError("Inspection must be an object")
    return value


def bytes_ref(raw: bytes) -> str:
    return "sha256:" + sha256(raw).hexdigest()


def execute_worker(*_args, **_kwargs):
    raise RuntimeError("metrology clearance worker blocked: " + RCI_CLONE_ERROR)

def _text(value):
    if type(value) is not str or not value.strip() or len(value) > 160:
        raise ValueError("Expected bounded nonempty reference")


def _number(value, low=-1e4, high=1e4):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or not low <= value <= high
    ):
        raise ValueError("Expected bounded finite number")


def _vector(value, length=3):
    if type(value) is not list or len(value) != length:
        raise ValueError("Wrong vector dimension")
    for item in value:
        _number(item)


def inspection(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= MAX_BYTES:
        raise ValueError("Inspection exceeds 48 KiB")
    s = parse(raw)
    keys(
        s,
        {
            "schema",
            "profile",
            "inspection_ref",
            "origin",
            "model",
            "scan",
            "frame",
            "pose",
            "calibration",
            "requirement",
            "target_element",
        },
    )
    if (
        s["schema"] != SCHEMA
        or s["profile"] != PROFILE
        or s["origin"] not in ("synthetic", "recorded")
    ):
        raise ValueError("Unsupported inspection profile or origin")
    if (
        type(s["inspection_ref"]) is not str
        or re.fullmatch(r"inspection:[a-zA-Z0-9_-]{1,64}", s["inspection_ref"]) is None
    ):
        raise ValueError("Expected opaque inspection reference")
    for name in ("frame", "target_element"):
        _text(s[name])
    m = s["model"]
    keys(m, {"revision", "sha256", "bytes_b64"})
    _text(m["revision"])
    if type(m["bytes_b64"]) is not str or len(m["bytes_b64"]) > 22000:
        raise ValueError("Model exceeds bounded export budget")
    raw_model = base64.b64decode(m["bytes_b64"], validate=True)
    if (
        not raw_model
        or bytes_ref(raw_model) != m["sha256"]
        or base64.b64encode(raw_model).decode() != m["bytes_b64"]
    ):
        raise ValueError("Model byte binding differs")
    if len(re.findall(r"#\d+\s*=", raw_model.decode("utf-8"))) > 256:
        raise ValueError("Model exceeds 256 STEP records")
    scan = s["scan"]
    keys(scan, {"capture_ref", "frame", "unit", "points_m"})
    _text(scan["capture_ref"])
    _text(scan["frame"])
    if scan["unit"] != "m":
        raise ValueError("Scan frame or units differ")
    if type(scan["points_m"]) is not list or not 10 <= len(scan["points_m"]) <= 1024:
        raise ValueError("Scan requires 10..1024 points")
    for row in scan["points_m"]:
        _vector(row)
    p = s["pose"]
    keys(
        p,
        {
            "basis",
            "control_ref",
            "model_sha256",
            "capture_ref",
            "frame",
            "scan_frame",
            "yaw",
            "translation_m",
            "covariance",
        },
    )
    if p["basis"] not in ("independent_control", "model_alignment", "unknown"):
        raise ValueError("Unknown pose basis")
    if p["scan_frame"] != scan["frame"]:
        raise ValueError("Pose scan frame differs")
    _text(p["control_ref"])
    _number(p["yaw"], -math.pi, math.pi)
    _vector(p["translation_m"])
    if (p["model_sha256"], p["capture_ref"], p["frame"]) != (
        m["sha256"],
        scan["capture_ref"],
        s["frame"],
    ):
        raise ValueError("Pose applicability differs")
    if type(p["covariance"]) is not list or len(p["covariance"]) != 4:
        raise ValueError("Pose covariance requires yaw, tx, ty, tz")
    for row in p["covariance"]:
        _vector(row, 4)
    from odsp.covariance_artifact import _cholesky_ok
    if not _cholesky_ok(p["covariance"]):
        raise ValueError("Pose covariance must be positive definite")
    c = s["calibration"]
    keys(
        c,
        {
            "record_ref",
            "capture_ref",
            "applicability",
            "sensor_sigma_m",
            "systematic_sigma_m",
            "uncertainty_policy",
            "prior_cross_covariance",
        },
    )
    if c["uncertainty_policy"] != "independent_sampling_pose_systematic" or c[
        "prior_cross_covariance"
    ] not in ("declared_independent", "unknown"):
        raise ValueError("Declare uncertainty decomposition and prior cross covariance")
    _text(c["record_ref"])
    if c["capture_ref"] != scan["capture_ref"] or c["applicability"] not in (
        "declared_applicable",
        "unknown",
        "expired",
    ):
        raise ValueError("Calibration applicability differs")
    for k in ("sensor_sigma_m", "systematic_sigma_m"):
        _number(c[k], 1e-9, 1)
    r = s["requirement"]
    keys(
        r,
        {
            "id",
            "revision",
            "model_sha256",
            "frame",
            "minimum_m",
            "confidence",
            "position_sigma_m",
            "proposed",
        },
    )
    _text(r["id"])
    _text(r["revision"])
    if r["model_sha256"] != m["sha256"] or r["frame"] != s["frame"]:
        raise ValueError("Requirement model/frame differs")
    _number(r["minimum_m"], 0, 100)
    _number(r["confidence"], 0.500001, 0.999999)
    _number(r["position_sigma_m"], 0, 1)
    b = r["proposed"]
    keys(b, {"origin", "yaw", "extents"})
    _vector(b["origin"])
    _vector(b["extents"])
    _number(b["yaw"], -math.pi, math.pi)
    for v in b["extents"]:
        _number(v, 1e-6, 100)
    return s


