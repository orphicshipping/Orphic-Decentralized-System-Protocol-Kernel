# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Offline intake. A source is an instrument: rights, method, schema, freshness.

Drift puts the source on a quarantine hold. It does not admit state and it
does not collect person-oriented records.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from odsp.canonical import canonical_bytes, sha256_digest
from odsp.records import validate_gnss_rtk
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


def ingest_gnss_file(raw: bytes, registration: dict[str, Any]) -> dict[str, Any]:
    payload = json.loads(raw.decode("utf-8"))
    check_schema(registration, payload)
    checked = validate_gnss_rtk(payload)
    if checked.get("subject_class") == "person":
        raise Refusal(DOMAIN_FORBIDDEN, "Person-oriented collection is out of scope.")
    return {"receipt": sha256_digest(canonical_bytes(checked)), "capture_type": "geo.gnss_rtk", "admitted": False}


def ingest_raster_scene(raw: bytes, registration: dict[str, Any]) -> dict[str, Any]:
    payload = json.loads(raw.decode("utf-8"))
    check_schema(registration, payload)
    entity = payload.get("spatial", {}).get("entity", {})
    if entity.get("kind") not in {"organization", "site", "shipment"}:
        raise Refusal(DOMAIN_FORBIDDEN, "Raster intake accepts industrial entities only.")
    return {"receipt": sha256_digest(raw), "capture_type": "geo.raster_scene", "admitted": False, "executed_worker": False}
