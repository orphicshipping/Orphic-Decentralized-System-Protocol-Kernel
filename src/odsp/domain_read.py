# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""GIS and metrology reads.

Adapted from the pilot src/ciw/domain_read_profile.py. Finance and trade are
not domains of this service. Reads do not authorize execution.
"""

from __future__ import annotations

from typing import Any

from odsp.refusals import DOMAIN_FORBIDDEN, Refusal

READ_TOOLS = ("ncp_domain_read_describe", "ncp_domain_read_list", "ncp_domain_read_record")
KEPT_DOMAINS = frozenset({"gis", "metrology"})
AUTHORITY = {
    "physical_qualification": "not_established",
    "calibration_authenticity": "not_established",
    "state_admission": "not_performed",
    "actuation": "not_permitted",
    "standards_compliance": "not_established",
    "approval": "not_granted",
}


def describe() -> dict[str, Any]:
    return {
        "tools": list(READ_TOOLS),
        "domains": sorted(KEPT_DOMAINS),
        "authorizes_execution": False,
    }


def read_record(domain: str, record: dict[str, Any]) -> dict[str, Any]:
    if domain not in KEPT_DOMAINS:
        raise Refusal(DOMAIN_FORBIDDEN, "That domain is not on the internal surface.")
    if domain == "metrology":
        if record.get("schema") != "ciw.metrology-case.v1" or not isinstance(record.get("profile"), str):
            raise ValueError("metrology record schema is not ciw.metrology-case.v1")
        if "inspection_ref" in record:
            from odsp.metrology_contract import case, encode

            case(encode(record))
        return {
            "domain": domain,
            "record": {"schema": record["schema"], "profile": record["profile"], "authority": dict(AUTHORITY)},
            "authorizes_execution": False,
        }
    if record.get("schema") != "ciw.geomatics-record.v1":
        raise ValueError("gis record schema is not ciw.geomatics-record.v1")
    if not isinstance(record.get("crs"), str) or not record["crs"]:
        raise ValueError("gis record requires a CRS")
    return {"domain": "gis", "record": {"schema": record["schema"], "crs": record["crs"]}, "authorizes_execution": False}
