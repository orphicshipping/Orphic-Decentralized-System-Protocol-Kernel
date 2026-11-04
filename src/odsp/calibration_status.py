# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only calibration applicability for one serving time.

Adapted from the pilot src/ciw/calibration_status.py. The status does not
enter an evidence digest and does not authenticate the profile. The RCI
repository pin f863bdd69d49224e0cdc871943bbb052e5b0a975 is not checked out
here, so this function does not execute that adapter.
"""

from __future__ import annotations

from datetime import datetime, timezone
import re

_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})\Z")


def _timestamp(value: object, name: str, *, strict: bool = False) -> datetime:
    if not isinstance(value, str) or (strict and _TIMESTAMP.fullmatch(value) is None):
        raise ValueError(f"{name} must be a timezone-aware ISO timestamp with seconds")
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{name} must be a valid timezone-aware ISO timestamp") from exc
    if result.utcoffset() is None:
        raise ValueError(f"{name} must include a timezone")
    return result


def calibration_status(run: dict, evaluated_at: str | None = None) -> list[dict]:
    now = datetime.now(timezone.utc) if evaluated_at is None else _timestamp(evaluated_at, "evaluated_at", strict=True)
    serving_time = now.astimezone(timezone.utc).isoformat()
    source = run.get("metadata", {}).get("rci_source")
    if source is None:
        return []
    try:
        sensors = source["sensors"]
        if not isinstance(sensors, list):
            raise ValueError("Calibration sensors must be a list")
        statuses = []
        for sensor in sensors:
            measurement = sensor["measurement"]
            profile = measurement["calibration"]
            records = measurement["records"]
            if not isinstance(records, list) or len(records) != 1:
                raise ValueError("Calibration serving status requires one observation per sensor")
            record = records[0]
            start = _timestamp(profile["valid_from"], "calibration valid_from")
            end = _timestamp(profile["valid_until"], "calibration valid_until")
            acquired = _timestamp(record["observed_at"], "observation observed_at")
            if end <= start:
                raise ValueError("Calibration valid_until must be after valid_from")
            applicable = start <= acquired < end
            version = record.get("schema")
            if version == "measurement-record.v1":
                if "acquisition_applicability" in record:
                    raise ValueError("Legacy v1 cannot claim a persisted v2 applicability artifact")
                provenance = "derived.legacy-v1"
                basis = "legacy_declared_acquisition_time"
            else:
                raise ValueError("Unknown calibration measurement record schema")
            statuses.append(
                {
                    "source": sensor["name"],
                    "calibration_id": profile["calibration_id"],
                    "valid_from": profile["valid_from"],
                    "valid_until": profile["valid_until"],
                    "acquisition": {
                        "observed_at": record["observed_at"],
                        "applicable_at_acquisition": applicable,
                        "basis": basis,
                        "provenance": provenance,
                    },
                    "serving": {
                        "evaluated_at": serving_time,
                        "expired": now >= end,
                        "not_yet_valid": now < start,
                        "current_applicability": start <= now < end,
                    },
                }
            )
        return statuses
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError("Invalid retained calibration source structure") from exc
