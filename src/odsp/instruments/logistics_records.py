# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Fixture reads for logistics operational records.

Ported from the pilot src/ciw/logistics_profile.py at odsp-pilot-extract
34361b98. The adapter contract commit is the profile PIN. This instrument
reads a host-supplied fixture. It does not open an endpoint, and it does not
authorize execution.
"""

from __future__ import annotations

import re
import sys
from typing import Any

try:
    from odsp.canonical import canonical_bytes, digest_of
    from odsp.screening import PERSON_KEYS
except ImportError:
    import importlib.util

    _spec = importlib.util.spec_from_file_location("canonical", "/app/canonical.py")
    if _spec is None or _spec.loader is None:
        raise
    _canonical = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_canonical)
    canonical_bytes = _canonical.canonical_bytes
    digest_of = _canonical.digest_of
    PERSON_KEYS = frozenset({"person", "person_id", "person_subject", "person_name", "individual"})

INSTRUMENT_ID = "logistics.operational_records@1.0.0"
CONTRACT = "217a09016116123a5be95544b870e990c895e142"
_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}\Z")
_DIGEST = re.compile(r"sha256:[a-fA-F0-9]{64}\Z")
_KINDS = frozenset(("workflow", "acquisition", "compute", "observation", "catalog", "state", "twin", "package"))
_LIVE_KEYS = frozenset({"endpoint", "token", "url", "authorization"})


def _exact(value: Any, required: set[str]) -> None:
    if type(value) is not dict or set(value) != required:
        raise ValueError("invalid_arguments")


def _identifier(value: Any) -> str:
    if type(value) is not str or _ID.fullmatch(value) is None:
        raise ValueError("invalid_identifier")
    return value


def selector(value: Any) -> dict[str, Any]:
    """Closed selector from the pilot. A delivery or submit mode is refused."""
    if type(value) is not dict:
        raise ValueError("invalid_selector")
    kind = value.get("kind")
    fields = {
        "acquisition": ["planId"],
        "compute": ["jobId", "include"],
        "observation": ["observationId", "observationDigest"],
        "catalog": [],
        "state": ["entityId", "validAt", "knownAt"],
        "twin": ["projectionId"],
    }
    if kind == "workflow":
        mode = value.get("mode")
        if mode not in ("plan", "run"):
            raise ValueError("invalid_selector")
        needed = ["mode", "planId"] + (["runId"] if mode == "run" else [])
    elif kind == "package":
        if value.get("mode") != "manifest":
            raise ValueError("invalid_selector")
        needed = ["mode", "packageId", "version"]
    elif kind in fields:
        needed = fields[kind]
    else:
        raise ValueError("invalid_selector")
    _exact(value, {"kind", *needed})
    for key in needed:
        item = value[key]
        if key == "include":
            if item not in ("status", "result"):
                raise ValueError("invalid_selector")
        elif key == "observationDigest":
            if type(item) is not str or _DIGEST.fullmatch(item) is None:
                raise ValueError("invalid_digest")
        elif key in ("validAt", "knownAt"):
            if type(item) is not str or not 1 <= len(item) <= 256 or any(ord(char) < 32 or ord(char) == 127 for char in item):
                raise ValueError("invalid_time")
        else:
            _identifier(item)
    return dict(value)


def _refuse_live(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if key in _LIVE_KEYS:
                raise ValueError("live_endpoint_refused")
            if isinstance(item, str) and (item.startswith("http://") or item.startswith("https://")):
                raise ValueError("live_endpoint_refused")
            _refuse_live(item)
    elif isinstance(value, list):
        for item in value:
            _refuse_live(item)


def _refuse_person(value: Any) -> None:
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str) and key.strip().lower() in PERSON_KEYS:
                raise ValueError("person_field_refused")
            if key == "subject_class" and item == "person":
                raise ValueError("person_field_refused")
            _refuse_person(item)
    elif isinstance(value, list):
        for item in value:
            _refuse_person(item)


def _record_count(source: dict[str, Any], fixture: dict[str, Any]) -> int:
    kind = source["kind"]
    if kind == "catalog":
        catalog = fixture.get("capabilities")
        if type(catalog) is not dict or catalog.get("contract") != "capability.catalog.v1":
            raise ValueError("invalid_catalog")
        if catalog.get("executionAuthorized") is not False:
            raise ValueError("authorizes_execution")
        definitions = catalog.get("definitions")
        if type(definitions) is not list:
            raise ValueError("invalid_catalog")
        return len(definitions)
    if kind == "compute":
        if fixture.get("jobId") != source["jobId"] or fixture.get("include") != source["include"]:
            raise ValueError("invalid_job")
        return 1
    return 1


def read_records(job: dict[str, Any]) -> dict[str, Any]:
    if job.get("instrument_id") != INSTRUMENT_ID or job.get("parameters") != {"read": "fixture"}:
        raise ValueError("parameters")
    capture = job["capture"]
    if job["input_digest"] != digest_of(capture):
        raise ValueError("digest")
    if capture.get("capture_type") != "logistics.operational_records" or capture.get("schema") != "odsp.logistics_fixture.v1":
        raise ValueError("types")
    _refuse_live(capture)
    _refuse_person(capture)
    source = selector(capture.get("selector"))
    fixture = capture.get("fixture")
    if type(fixture) is not dict:
        raise ValueError("fixture")
    count = _record_count(source, fixture)
    return {
        "schema": "odsp.logistics_records_result.v1",
        "instrument_id": INSTRUMENT_ID,
        "needs_review": True,
        "input_digest": job["input_digest"],
        "adapter_contract_commit": CONTRACT,
        "source_kind": source["kind"],
        "synthetic": True,
        "live_endpoint": False,
        "authorizes_execution": False,
        "record_count": count,
    }


def main() -> int:
    try:
        job = __import__("json").loads(open("/app/job.json", encoding="utf-8").read())
        result = read_records(job)
    except Exception:
        sys.stdout.write(__import__("json").dumps({"ok": False, "origin": "instrument", "detail": "invalid_job"}))
        return 1
    sys.stdout.write(canonical_bytes(result).decode("ascii"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
