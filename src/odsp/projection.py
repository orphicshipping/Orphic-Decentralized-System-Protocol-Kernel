# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Held projection for a material-substitution investigation.

Each input keeps its own identity, unit, clock, and uncertainty. The
projection says what is known, what is inferred, and what conflicts. The
decision stays with the operator. Fixtures are example data.
"""

from __future__ import annotations

from typing import Any

from odsp.canonical import canonical_bytes, sha256_digest

_ROLES = ("design_tolerance", "supplier_lot", "facility_capability", "route_exposure")


def _identify(role: str, body: dict[str, Any]) -> dict[str, Any]:
    if body.get("unit") is None or body.get("clock") is None or "uncertainty" not in body:
        raise ValueError(f"{role} needs a unit, a clock, and an uncertainty")
    identity = sha256_digest(canonical_bytes({"role": role, "body": body}))
    return {"role": role, "identity": identity, "unit": body["unit"], "clock": body["clock"], "uncertainty": body["uncertainty"], "body": body}


def _identify_conditions(body: dict[str, Any]) -> dict[str, Any]:
    """Test conditions are their own record. They do not inherit the measurement clock."""
    if not isinstance(body, dict) or "temperature_k" not in body or "method" not in body:
        raise ValueError("test conditions need a temperature and a method")
    identity = sha256_digest(canonical_bytes({"role": "test_conditions", "body": body}))
    return {
        "role": "test_conditions",
        "identity": identity,
        "unit": "K",
        "clock": None,
        "uncertainty": None,
        "body": body,
    }


def held_projection(case: dict[str, Any]) -> dict[str, Any]:
    if case.get("label") != "example data":
        raise ValueError("This reference workflow accepts labelled example data")
    measured_body = dict(case["measured_property"])
    conditions = measured_body.pop("test_conditions", None)
    if not isinstance(conditions, dict):
        raise ValueError("test conditions are a separate record")
    records = [_identify("measured_property", measured_body), _identify_conditions(conditions)]
    records.extend(_identify(role, case[role]) for role in _ROLES)
    measured = case["measured_property"]
    tolerance = case["design_tolerance"]
    conflicts = []
    if measured["unit"] == tolerance["unit"] and measured["value"] + measured["uncertainty"] < tolerance["minimum"]:
        conflicts.append(
            {
                "kind": "property_below_tolerance",
                "known": f"{measured['value']} {measured['unit']} at {measured['clock']}",
                "required": f"minimum {tolerance['minimum']} {tolerance['unit']}",
            }
        )
    inferred = [
        {
            "statement": "The supplier lot is not the measurement. Lot identity stays separate from the measured property.",
            "lot_id": case["supplier_lot"]["lot_id"],
            "property_id": measured["property_id"],
        }
    ]
    if case["route_exposure"].get("humidity_exposure") == "uncontrolled":
        inferred.append({"statement": "Route humidity is uncontrolled, so the measured property is not transported unchanged."})
    projection = {
        "schema": "odsp.held_projection.v1",
        "label": "example data",
        "records": [{key: item[key] for key in ("role", "identity", "unit", "clock", "uncertainty")} for item in records],
        "known": [f"{item['role']} {item['identity']}" for item in records],
        "inferred": inferred,
        "conflicts": conflicts,
        "pending_decision": {
            "owner": "operator",
            "question": "Accept, reject, or request another test of the example substitution.",
            "written": False,
        },
        "authorizes_action": False,
    }
    projection["identity"] = sha256_digest(canonical_bytes(projection))
    identities = [item["identity"] for item in records]
    if len(set(identities)) != len(identities):
        raise ValueError("stage records collapsed to one identity")
    return projection
