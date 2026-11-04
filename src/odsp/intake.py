# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline intake. A source is an instrument: rights, method, schema, freshness.

Drift puts the source on a quarantine hold. It does not admit state and it
does not collect person-oriented records.
"""

from __future__ import annotations

import base64
import json
import math
import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Any

from odsp.canonical import canonical_bytes, sha256_digest
from odsp.records import CaptureRejected, validate_gnss_rtk
from odsp.refusals import DOMAIN_FORBIDDEN, INVALID_ARGUMENT, Refusal

_METHODS = frozenset({"offline_file", "recorded_journal"})
_RIGHTS = frozenset({"operator_supplied", "public_official", "synthetic", "licensed"})


def register_source(declaration: dict[str, Any]) -> dict[str, Any]:
    required = {"source_id", "rights", "collection_method", "schema", "freshness_policy"}
    if set(declaration) != required:
        raise Refusal(INVALID_ARGUMENT, "A source registration needs rights, method, schema, and freshness.")
    if declaration["rights"] not in _RIGHTS or declaration["collection_method"] not in _METHODS:
        raise Refusal(INVALID_ARGUMENT, "Unsupported source rights or collection method.")
    policy = declaration["freshness_policy"]
    if not isinstance(policy, dict) or not isinstance(policy.get("max_age_seconds"), int) or policy["max_age_seconds"] < 0:
        raise Refusal(INVALID_ARGUMENT, "Freshness policy needs a nonnegative max_age_seconds.")
    if declaration["schema"] not in {"odsp.gnss_rtk_capture.v1", "gsc.rs-scene-request.v1"}:
        raise Refusal(INVALID_ARGUMENT, "This intake accepts GNSS/RTK captures and raster scene requests.")
    identity = sha256_digest(canonical_bytes(declaration))
    return {"identity": identity, "declaration": declaration, "status": "registered", "authorizes_admission": False}


def check_schema(registration: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    expected = registration["declaration"]["schema"]
    if payload.get("schema") != expected and not (expected == "gsc.rs-scene-request.v1" and payload.get("operation") == "rs.scene.admit"):
        raise Refusal(INVALID_ARGUMENT, "Payload schema does not match the registered source.")
    return {"schema_ok": True, "source": registration["identity"]}


def check_freshness(registration: dict[str, Any], observed_at: str, *, now: str) -> dict[str, Any]:
    observed = datetime.fromisoformat(observed_at.replace("Z", "+00:00"))
    current = datetime.fromisoformat(now.replace("Z", "+00:00"))
    if observed.utcoffset() is None or current.utcoffset() is None:
        raise Refusal(INVALID_ARGUMENT, "Freshness timestamps need timezones.")
    age = (current - observed).total_seconds()
    limit = registration["declaration"]["freshness_policy"]["max_age_seconds"]
    return {"fresh": 0 <= age <= limit, "age_seconds": age, "max_age_seconds": limit}


def drift_hold(registration: dict[str, Any], *, baseline: float, observed: float, limit: float) -> dict[str, Any]:
    if abs(observed - baseline) > limit:
        return {
            "source": registration["identity"],
            "status": "quarantine",
            "reason": "drift",
            "authorizes_admission": False,
        }
    return {"source": registration["identity"], "status": "within_bound", "authorizes_admission": False}


def _refused(code: str, message: str) -> dict[str, Any]:
    return {
        "status": "refused",
        "code": code,
        "message": message,
        "authorizes_admission": False,
        "admitted": False,
    }


def _reject_non_finite(token: str) -> None:
    raise ValueError(token)


def parse_intake(raw: bytes) -> dict[str, Any]:
    """Parse payload bytes and reject NaN, Infinity, and non-objects.

    The returned object is safe to hash with canonical_bytes. Malformed
    input is a refusal envelope, not a parser exception.
    """
    try:
        value = json.loads(raw.decode("utf-8"), parse_constant=_reject_non_finite)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        return _refused(INVALID_ARGUMENT, "Intake payload is not JSON without non-finite numbers.")
    if not isinstance(value, dict):
        return _refused(INVALID_ARGUMENT, "Intake payload is not an object.")
    try:
        canonical_bytes(value)
    except (TypeError, ValueError):
        return _refused(INVALID_ARGUMENT, "Intake payload is not canonical JSON.")
    return value


def _hold_freshness(registration: dict[str, Any], observed_at: str, *, now: str) -> dict[str, Any] | None:
    try:
        fresh = check_freshness(registration, observed_at, now=now)
    except (Refusal, ValueError):
        return _refused(INVALID_ARGUMENT, "Freshness timestamps need timezones.")
    if not fresh["fresh"]:
        return {
            "status": "refused",
            "code": "freshness_hold",
            "authorizes_admission": False,
            "admitted": False,
            "age_seconds": fresh["age_seconds"],
            "max_age_seconds": fresh["max_age_seconds"],
        }
    return None


def _hold_drift(
    registration: dict[str, Any],
    *,
    baseline: float | None,
    observed: float | None,
    drift_limit: float | None,
) -> dict[str, Any] | None:
    if baseline is None and observed is None and drift_limit is None:
        return None
    if baseline is None or observed is None or drift_limit is None:
        return _refused(INVALID_ARGUMENT, "Drift hold needs baseline, observed, and limit together.")
    if not all(math.isfinite(item) for item in (baseline, observed, drift_limit)):
        return _refused(INVALID_ARGUMENT, "Drift hold rejects non-finite values.")
    held = drift_hold(registration, baseline=baseline, observed=observed, limit=drift_limit)
    if held["status"] == "quarantine":
        held["admitted"] = False
        return held
    return None


def ingest_gnss_file(
    raw: bytes,
    registration: dict[str, Any],
    *,
    now: str,
    baseline: float | None = None,
    observed: float | None = None,
    drift_limit: float | None = None,
) -> dict[str, Any]:
    payload = parse_intake(raw)
    if payload.get("status") == "refused":
        return payload
    try:
        check_schema(registration, payload)
        checked = validate_gnss_rtk(payload)
    except CaptureRejected as exc:
        return _refused(INVALID_ARGUMENT, str(exc))
    if checked.get("subject_class") == "person":
        raise Refusal(DOMAIN_FORBIDDEN, "Person-oriented collection is out of scope.")
    stale = _hold_freshness(registration, str(checked["epoch"]), now=now)
    if stale is not None:
        return stale
    drifted = _hold_drift(registration, baseline=baseline, observed=observed, drift_limit=drift_limit)
    if drifted is not None:
        return drifted
    encoded = canonical_bytes(checked)
    return {"receipt": sha256_digest(encoded), "capture_type": "geo.gnss_rtk", "admitted": False}


def ingest_raster_scene(
    raw: bytes,
    registration: dict[str, Any],
    *,
    now: str,
    baseline: float | None = None,
    observed: float | None = None,
    drift_limit: float | None = None,
) -> dict[str, Any]:
    payload = parse_intake(raw)
    if payload.get("status") == "refused":
        return payload
    check_schema(registration, payload)
    entity = payload.get("spatial", {}).get("entity", {})
    if not isinstance(entity, dict) or entity.get("kind") not in {"organization", "site", "shipment"}:
        raise Refusal(DOMAIN_FORBIDDEN, "Raster intake accepts industrial entities only.")
    window = payload.get("spatial", {}).get("time_window", {})
    observed_at = window.get("end") if isinstance(window, dict) else None
    if not isinstance(observed_at, str):
        return _refused(INVALID_ARGUMENT, "Raster intake needs spatial.time_window.end.")
    stale = _hold_freshness(registration, observed_at, now=now)
    if stale is not None:
        return stale
    drifted = _hold_drift(registration, baseline=baseline, observed=observed, drift_limit=drift_limit)
    if drifted is not None:
        return drifted
    encoded = canonical_bytes(payload)
    return {
        "receipt": sha256_digest(encoded),
        "capture_type": "geo.raster_scene",
        "admitted": False,
        "executed_worker": False,
    }


# Offline observation envelopes from the pilot src/ciw/offline_intake.py.
# These interpret a host-selected capture. They do not open a device, broker, or socket.
_OFFLINE_PROTOCOLS = ("ros2.joint-state.v1", "opcua.scalar.v1", "mqtt.scalar-observation.v1")
_OFFLINE_UNSUPPORTED = (
    "raw_ros_bag",
    "opcua_wire",
    "mqtt_wire",
    "live_connection",
    "commands",
    "subscriptions",
    "retention",
    "state_admission",
)
_OFFLINE_CLAIMS = {
    "authorizes_execution": False,
    "authorizes_state_admission": False,
    "physical_validity_established": False,
    "control_authority": False,
    "live_source_read": False,
}
_OFFLINE_TIME = re.compile(r"(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.\d{1,9})?Z\Z")
_OFFLINE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}\Z")
_MQTT_SCHEMA = "odsp.scalar-observation.v1"


class _IntakeShape(Exception):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _closed(value: Any, required: set[str]) -> None:
    if type(value) is not dict or set(value) != required:
        raise _IntakeShape("intake_contract_refused")


def _integer(value: Any, low: int, high: int) -> None:
    if type(value) is not int or not low <= value <= high:
        raise _IntakeShape("invalid_intake_number")


def _text(value: Any, limit: int, *, nonempty: bool = True) -> str:
    if type(value) is not str or len(value) > limit or (nonempty and value == ""):
        raise _IntakeShape("intake_contract_refused")
    return value


def _instant(value: Any) -> str:
    if type(value) is not str or _OFFLINE_TIME.fullmatch(value) is None:
        raise _IntakeShape("invalid_intake_time")
    try:
        datetime.fromisoformat(value[:19])
    except ValueError:
        raise _IntakeShape("invalid_intake_time") from None
    return value


def _finite(value: Any) -> float:
    if type(value) not in (int, float) or isinstance(value, bool) or not math.isfinite(value) or abs(value) > 1e150:
        raise _IntakeShape("invalid_intake_number")
    return value


def _identifier(value: Any) -> str:
    if type(value) is not str or _OFFLINE_ID.fullmatch(value) is None:
        raise _IntakeShape("invalid_intake_identifier")
    return value


def _ros_joint(value: Any) -> dict[str, Any]:
    """Pilot _ros: host-declared joint types, with clock synchronization not established."""
    _closed(value, {"stamp", "clock", "frame_id", "name", "joint_type", "position", "velocity", "effort"})
    _closed(value["stamp"], {"sec", "nanosec"})
    _integer(value["stamp"]["sec"], -(2**31), 2**31 - 1)
    _integer(value["stamp"]["nanosec"], 0, 999999999)
    _closed(value["clock"], {"domain", "clock_id"})
    if value["clock"]["domain"] not in ("simulation", "source"):
        raise _IntakeShape("invalid_intake_clock")
    _identifier(value["clock"]["clock_id"])
    _text(value["frame_id"], 128, nonempty=False)
    names = value["name"]
    if type(names) is not list or not 1 <= len(names) <= 64:
        raise _IntakeShape("intake_joint_limit")
    for name in names:
        _identifier(name)
    if len(set(names)) != len(names):
        raise _IntakeShape("duplicate_intake_joint")
    kinds = value["joint_type"]
    if type(kinds) is not list or len(kinds) != len(names) or any(kind not in ("revolute", "prismatic") for kind in kinds):
        raise _IntakeShape("invalid_intake_joint_type")
    for field in ("position", "velocity", "effort"):
        values = value[field]
        if type(values) is not list or len(values) not in (0, len(names)):
            raise _IntakeShape("intake_joint_length_mismatch")
        for sample in values:
            _finite(sample)
    joints = []
    for index, name in enumerate(names):
        units = ("rad", "rad/s", "N.m") if kinds[index] == "revolute" else ("m", "m/s", "N")
        joints.append(
            {
                "name": name,
                "joint_type": kinds[index],
                **{
                    field: {"value": value[field][index] if value[field] else None, "unit": unit}
                    for field, unit in zip(("position", "velocity", "effort"), units)
                },
            }
        )
    return {
        "kind": "joint_state",
        "clock": deepcopy(value["clock"]),
        "stamp": deepcopy(value["stamp"]),
        "frame_id": value["frame_id"],
        "joints": joints,
        "units_basis": "host_declared_joint_types",
        "clock_synchronization": "not_established",
        "empty_observation": not any(value[key] for key in ("position", "velocity", "effort")),
    }


def _opcua_scalar(value: Any) -> dict[str, Any]:
    """Pilot _opcua: a bad or reserved status withholds the value."""
    _closed(
        value,
        {"node_id", "datatype", "value", "unit", "status_code", "source_timestamp", "server_timestamp"},
    )
    node_id = _text(value["node_id"], 256)
    if any(ord(char) < 32 or ord(char) == 127 for char in node_id):
        raise _IntakeShape("invalid_intake_node")
    if type(value["datatype"]) is not str or value["datatype"] not in ("Boolean", "Int32", "UInt32", "Double", "String"):
        raise _IntakeShape("unsupported_intake_datatype")
    _integer(value["status_code"], 0, 2**32 - 1)
    severity = ("good", "uncertain", "bad", "reserved")[value["status_code"] >> 30]
    for field in ("source_timestamp", "server_timestamp"):
        if value[field] is not None:
            _instant(value[field])
    _text(value["unit"], 32, nonempty=False)
    sample, datatype = value["value"], value["datatype"]
    if sample is None:
        if severity == "good":
            raise _IntakeShape("intake_good_value_missing")
    elif datatype == "Boolean":
        if type(sample) is not bool:
            raise _IntakeShape("invalid_intake_boolean")
    elif datatype == "Int32":
        _integer(sample, -(2**31), 2**31 - 1)
    elif datatype == "UInt32":
        _integer(sample, 0, 2**32 - 1)
    elif datatype == "Double":
        _finite(sample)
    else:
        _text(sample, 256, nonempty=False)
    # Preserve the submitted observation separately. Do not present a bad or
    # reserved value as an available observation.
    available = sample is not None and severity in ("good", "uncertain")
    return {
        "kind": "scalar",
        "node_id": node_id,
        "datatype": datatype,
        "value": deepcopy(sample) if severity in ("good", "uncertain") else None,
        "unit": value["unit"],
        "reported_quality": severity,
        "reported_quality_verified": False,
        "reported_value_available": available,
        "source_timestamp": value["source_timestamp"],
        "server_timestamp": value["server_timestamp"],
        "clock_status": "source_time_missing" if value["source_timestamp"] is None else "source_declared",
    }


def _mqtt_scalar(value: Any) -> dict[str, Any]:
    """Pilot _mqtt: control messages are refused and delivery flags stay unverified."""
    _closed(value, {"message_type", "topic", "qos", "retain", "duplicate", "payload_b64"})
    if value["message_type"] != "observation":
        raise _IntakeShape("intake_control_message_refused")
    topic = _text(value["topic"], 256)
    if len(topic.encode("utf-8")) > 256 or any(char in topic for char in ("\0", "+", "#")):
        raise _IntakeShape("invalid_intake_topic")
    _integer(value["qos"], 0, 2)
    if type(value["retain"]) is not bool or type(value["duplicate"]) is not bool:
        raise _IntakeShape("invalid_intake_delivery_flags")
    encoded = _text(value["payload_b64"], 5464)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, UnicodeError):
        raise _IntakeShape("invalid_intake_payload_encoding") from None
    if base64.b64encode(raw).decode("ascii") != encoded:
        raise _IntakeShape("invalid_intake_payload_encoding")
    if len(raw) > 4096:
        raise _IntakeShape("intake_contract_refused")
    try:
        payload = json.loads(raw.decode("utf-8"), parse_constant=_reject_non_finite)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError):
        raise _IntakeShape("intake_contract_refused") from None
    _closed(payload, {"schema", "value", "unit", "observed_at"})
    if payload["schema"] != _MQTT_SCHEMA:
        raise _IntakeShape("intake_control_message_refused")
    _finite(payload["value"])
    _text(payload["unit"], 32, nonempty=False)
    _instant(payload["observed_at"])
    return {
        "kind": "scalar",
        "topic": topic,
        "payload": payload,
        "payload_digest": sha256_digest(raw),
        "delivery_claims_verified": False,
        "qos": value["qos"],
        "retain": value["retain"],
        "duplicate": value["duplicate"],
    }


def interpret_offline(record: Any) -> dict[str, Any]:
    """Interpret one host-selected offline capture. Live sources stay refused."""
    claims = dict(_OFFLINE_CLAIMS)
    unsupported = list(_OFFLINE_UNSUPPORTED)
    try:
        if type(record) is not dict:
            raise _IntakeShape("intake_contract_refused")
        if record.get("subject_class") == "person":
            raise Refusal(DOMAIN_FORBIDDEN, "Person-oriented collection is out of scope.")
        protocol = record.get("protocol")
        if protocol in _OFFLINE_UNSUPPORTED:
            return {
                "status": "refused",
                "reason": "unsupported_intake_protocol",
                "unsupported": unsupported,
                **claims,
            }
        if type(protocol) is not str or protocol not in _OFFLINE_PROTOCOLS:
            raise _IntakeShape("unsupported_intake_protocol")
        if protocol == "opcua.scalar.v1":
            interpreted = _opcua_scalar(record.get("observation"))
        elif protocol == "mqtt.scalar-observation.v1":
            interpreted = _mqtt_scalar(record.get("observation"))
        else:
            interpreted = _ros_joint(record.get("observation"))
    except _IntakeShape as exc:
        return {"status": "refused", "reason": exc.reason, "unsupported": unsupported, **claims}
    return {
        "status": "ok",
        "protocol": protocol,
        "record": deepcopy(record),
        "interpreted": interpreted,
        "unsupported": unsupported,
        **claims,
    }
