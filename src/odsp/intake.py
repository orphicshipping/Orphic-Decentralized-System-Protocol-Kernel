# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline intake. A source is an instrument: rights, method, schema, freshness.

Drift puts the source on a quarantine hold. It does not admit state and it
does not collect person-oriented records.
"""

from __future__ import annotations

import json
import math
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
