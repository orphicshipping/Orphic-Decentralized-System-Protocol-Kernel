# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stage chain from the program charter.

evidence → admitted state → representation → computation → result → verification → decision.

Each stage has its own identity, its own grant, and its own audit event.
A computation result is not evidence and not admitted state. A decision is
operator-only and cites the results and verifications it used.
"""

from __future__ import annotations

from typing import Any

from odsp.canonical import canonical_bytes, sha256_digest
from odsp.refusals import DECISION_FORBIDDEN, INVALID_ARGUMENT, STAGE_FORBIDDEN, Refusal

STAGES = (
    "evidence",
    "admitted_state",
    "representation",
    "computation",
    "result",
    "verification",
    "decision",
)
GRANTS = {
    "evidence": "stage.evidence",
    "admitted_state": "stage.admit",
    "representation": "stage.representation",
    "computation": "stage.computation",
    "result": "stage.result",
    "verification": "stage.verification",
    "decision": "operator.decision",
}
COMPUTATION_SCHEMA = "odsp.computation_result.v1"
_FORBIDDEN_AS = frozenset({"evidence", "admitted_state"})
# Pilot src/ciw/services.py admit(), odsp-pilot-extract 34361b98.
_PIN_FIELDS = frozenset({"checkout", "python", "python_executable", "provider_revision", "pin", "repository", "configuration"})
_IDENTITY_FIELDS = frozenset({"owner", "principal", "agent_id"})


def refuse_control_fields(body: dict[str, Any]) -> None:
    """A stage record cannot select a pin or name a principal. The host supplies identity."""
    names = set(body)
    if _PIN_FIELDS & names:
        raise Refusal(INVALID_ARGUMENT, "A stage record cannot select a checkout or a pin.")
    if _IDENTITY_FIELDS & names:
        raise Refusal(INVALID_ARGUMENT, "A stage record cannot name a principal. The host supplies identity.")


def prepare_stage(
    stage: str,
    entity_id: str,
    body: dict[str, Any],
    *,
    actor: str,
    grants: frozenset[str] | set[str],
    cited_results: list[str] | None = None,
    cited_verifications: list[str] | None = None,
) -> dict[str, Any]:
    if stage not in STAGES:
        raise Refusal(INVALID_ARGUMENT, "Unknown stage.")
    if not isinstance(entity_id, str) or not entity_id.strip() or len(entity_id) > 128:
        raise Refusal(INVALID_ARGUMENT, "entity_id is required.")
    if not isinstance(body, dict) or body.get("record_type") != stage:
        raise Refusal(STAGE_FORBIDDEN, "Stage record_type does not match the stage being retained.")
    refuse_control_fields(body)
    # record_type already matches the stage, so a computation smuggled as
    # evidence is visible only on the schema.
    if stage in _FORBIDDEN_AS and body.get("schema") == COMPUTATION_SCHEMA:
        raise Refusal(STAGE_FORBIDDEN, "A computation result cannot be retained as evidence or admitted state.")
    if stage == "decision":
        if "operator.decision" not in set(grants or ()):
            raise Refusal(DECISION_FORBIDDEN, "Only an operator grant can write a decision.")
        results = cited_results or []
        verifications = cited_verifications or []
        if not results or not verifications:
            raise Refusal(INVALID_ARGUMENT, "A decision cites the results and verifications it used.")
        if any(not isinstance(item, str) or not item.startswith("sha256:") for item in [*results, *verifications]):
            raise Refusal(INVALID_ARGUMENT, "Citations must be content digests.")
    record = {
        "schema": "odsp.stage.v1",
        "stage": stage,
        "entity_id": entity_id,
        "grant": GRANTS[stage],
        "actor": actor,
        "body": body,
        "cited_results": list(cited_results or []),
        "cited_verifications": list(cited_verifications or []),
    }
    raw = canonical_bytes(record)
    record["identity"] = sha256_digest(raw)
    record["bytes"] = raw
    return record
