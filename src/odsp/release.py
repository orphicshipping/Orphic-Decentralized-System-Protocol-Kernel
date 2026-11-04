# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""A release is a sealed manifest at the decision end of the stage chain.

It names content-addressed evidence and results that are already retained.
It does not create source truth. One sha256 digest covers the whole manifest.
Attestation grades bind to that digest. Serving reads the activation pointer.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from odsp.canonical import digest_of
from odsp.provenance_graph import affected, graph_from_records
from odsp.refusals import (
    ACTUATION_FORBIDDEN,
    INVALID_ARGUMENT,
    RELEASE_ACTIVE,
    RELEASE_ALREADY_SEALED,
    RELEASE_EVIDENCE,
    RELEASE_GRADE,
    RELEASE_STALE,
    RELEASE_UNBOUND,
    RELEASE_UNSEALED,
    RELEASE_VERIFIER,
    Refusal,
)
from odsp.store import Store

GRADES = ("sealed", "attested", "independently_verified")
SCOPES = frozenset({"movement.logistics", "market.risk", "land.legal"})
_IGNORED = frozenset({"agent_id", "owner", "principal", "principal_id", "grants", "sealed_by"})
_MEMBER_ROLES = frozenset({"evidence", "result", "verification"})
_DECISIONS = frozenset({"resolved", "UNRESOLVED"})
_ENVELOPE_FIELDS = ("origin", "time", "clock_status", "frame", "calibration", "uncertainty")
_CLOCK = frozenset({"synchronized", "unspecified", "UNRESOLVED"})


def grade_rank(grade: str) -> int:
    try:
        return GRADES.index(grade)
    except ValueError as exc:
        raise Refusal(INVALID_ARGUMENT, "Unknown attestation grade.") from exc


def _digest(value: object) -> str:
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
        raise Refusal(INVALID_ARGUMENT, "A release member needs a sha256 digest.")
    return value


def manifest_from_body(body: dict[str, Any], *, actor: str) -> dict[str, Any]:
    """Build a manifest. Identity fields in the payload are ignored."""
    if not isinstance(body, dict):
        raise Refusal(INVALID_ARGUMENT, "A release body must be an object.")
    supplied = {key: value for key, value in body.items() if key not in _IGNORED}
    required = {
        "release_id",
        "scope",
        "members",
        "schema_decisions",
        "identity_decisions",
        "lineage",
        "coverage",
        "known_limits",
        "rights",
        "observation_envelope",
        "unresolved_uncertainty",
        "authorizes_equipment",
    }
    if set(supplied) - required - {"predecessor"} or not required <= set(supplied):
        raise Refusal(INVALID_ARGUMENT, "A release manifest is missing a required field.")
    if supplied["scope"] not in SCOPES:
        raise Refusal(INVALID_ARGUMENT, "Release scope is not a known domain.")
    if not isinstance(supplied["release_id"], str) or not supplied["release_id"]:
        raise Refusal(INVALID_ARGUMENT, "release_id is empty.")
    members = supplied["members"]
    if not isinstance(members, list) or not members:
        raise Refusal(INVALID_ARGUMENT, "A release needs at least one member digest.")
    cleaned_members = []
    for member in members:
        if not isinstance(member, dict) or set(member) != {"digest", "role"}:
            raise Refusal(INVALID_ARGUMENT, "A release member needs a digest and a role.")
        if member["role"] not in _MEMBER_ROLES:
            raise Refusal(INVALID_ARGUMENT, "A release member role is not evidence, result, or verification.")
        cleaned_members.append({"digest": _digest(member["digest"]), "role": member["role"]})
    for name in ("schema_decisions", "identity_decisions"):
        rows = supplied[name]
        if not isinstance(rows, list):
            raise Refusal(INVALID_ARGUMENT, "Identity and schema decisions must be a list.")
        for row in rows:
            if not isinstance(row, dict) or set(row) != {"subject", "value"} or row["value"] not in _DECISIONS:
                raise Refusal(INVALID_ARGUMENT, "A decision value must be resolved or UNRESOLVED.")
    if not isinstance(supplied["lineage"], list):
        raise Refusal(INVALID_ARGUMENT, "lineage must be a list.")
    if not isinstance(supplied["known_limits"], list) or not all(isinstance(item, str) for item in supplied["known_limits"]):
        raise Refusal(INVALID_ARGUMENT, "known_limits must be a list of strings.")
    coverage = supplied["coverage"]
    rights = supplied["rights"]
    if not isinstance(coverage, dict) or set(coverage) != {"statement", "gaps"}:
        raise Refusal(INVALID_ARGUMENT, "coverage needs a statement and gaps.")
    if not isinstance(rights, dict) or set(rights) != {"redistribution", "bounds"}:
        raise Refusal(INVALID_ARGUMENT, "rights needs redistribution and bounds.")
    predecessor = supplied.get("predecessor")
    if predecessor is not None:
        predecessor = _digest(predecessor)
    envelope = _observation_envelope(supplied["observation_envelope"], cleaned_members)
    unresolved = _unresolved_uncertainty(envelope, supplied["unresolved_uncertainty"])
    if supplied["authorizes_equipment"] is not False:
        raise Refusal(ACTUATION_FORBIDDEN, "A release confers no equipment authority.")
    return {
        "schema": "odsp.release_manifest.v1",
        "release_id": supplied["release_id"],
        "scope": supplied["scope"],
        "members": cleaned_members,
        "schema_decisions": supplied["schema_decisions"],
        "identity_decisions": supplied["identity_decisions"],
        "lineage": supplied["lineage"],
        "coverage": coverage,
        "known_limits": list(supplied["known_limits"]),
        "rights": rights,
        "observation_envelope": envelope,
        "unresolved_uncertainty": unresolved,
        "authorizes_equipment": False,
        "predecessor": predecessor,
        "sealed_by": actor,
    }


def _observation_envelope(value: object, members: list[dict[str, str]]) -> dict[str, str]:
    if not isinstance(value, dict) or set(value) != {"reference", *_ENVELOPE_FIELDS}:
        raise Refusal(INVALID_ARGUMENT, "An observation envelope needs a member reference and its fields.")
    reference = _digest(value["reference"])
    if reference not in {member["digest"] for member in members}:
        raise Refusal(RELEASE_EVIDENCE, "The observation envelope must reference a release member.")
    cleaned = {"reference": reference}
    for field in _ENVELOPE_FIELDS:
        item = value[field]
        if not isinstance(item, str) or not item:
            raise Refusal(INVALID_ARGUMENT, "An observation envelope field is empty.")
        cleaned[field] = item
    if cleaned["clock_status"] not in _CLOCK:
        raise Refusal(INVALID_ARGUMENT, "clock_status must be synchronized, unspecified, or UNRESOLVED.")
    if cleaned["calibration"] != "UNRESOLVED":
        _digest(cleaned["calibration"])
    return cleaned


def _unresolved_uncertainty(envelope: dict[str, str], declared: object) -> list[str]:
    if not isinstance(declared, list) or any(not isinstance(item, str) for item in declared):
        raise Refusal(INVALID_ARGUMENT, "unresolved_uncertainty must be a list of field names.")
    actual = [field for field in _ENVELOPE_FIELDS if envelope[field] == "UNRESOLVED"]
    if sorted(declared) != sorted(actual):
        raise Refusal(INVALID_ARGUMENT, "unresolved_uncertainty must name the UNRESOLVED envelope fields.")
    return actual


def current_grade(store: Store, digest: str) -> str | None:
    rows = store.release_grade_rows(digest)
    if not rows:
        return None
    return max((row["grade"] for row in rows), key=grade_rank)


def seal(store: Store, body: dict[str, Any], *, actor: str) -> dict[str, Any]:
    manifest = manifest_from_body(body, actor=actor)
    for member in manifest["members"]:
        if store.artifact_row(member["digest"]) is None and _stage(store, member["digest"]) is None:
            raise Refusal(RELEASE_EVIDENCE, "A release member is not a retained artifact.")
    try:
        digest = digest_of(manifest)
    except ValueError as exc:
        raise Refusal(INVALID_ARGUMENT, "A release manifest must be finite JSON.") from exc
    existing = store.get_release(digest)
    if existing is not None:
        raise Refusal(RELEASE_ALREADY_SEALED, "That release is already sealed.")

    def change() -> dict[str, Any]:
        try:
            store.put_release(digest=digest, scope=manifest["scope"], manifest=manifest, sealed_by=actor, commit=False)
            store.put_release_grade(digest=digest, grade="sealed", principal_id=actor, evidence_digest=None, commit=False)
        except sqlite3.IntegrityError as exc:
            raise Refusal(RELEASE_ALREADY_SEALED, "That release is already sealed.") from exc
        return {
            "digest": digest,
            "release_id": manifest["release_id"],
            "grade": "sealed",
            "scope": manifest["scope"],
            "authorizes_equipment": False,
        }

    store._commit_with_audit(
        change,
        principal_id=actor,
        kind="release",
        tool="operator.release_seal",
        code=None,
        subject_digest=digest,
        detail_of=lambda _receipt: {"phase": "seal", "scope": manifest["scope"], "release_id": manifest["release_id"]},
    )
    held = current_grade(store, digest) or "sealed"
    return {
        "digest": digest,
        "release_id": manifest["release_id"],
        "grade": held,
        "scope": manifest["scope"],
        "authorizes_equipment": False,
    }


def _refuse_closed_release(store: Store, digest: str) -> None:
    if store.release_closed(digest) in {"recalled", "superseded"}:
        raise Refusal(RELEASE_ACTIVE, "A recalled or superseded release cannot be attested.")


def attest(store: Store, *, digest: str, grade: str, evidence_digest: str | None, actor: str) -> dict[str, Any]:
    record = store.get_release(digest)
    if record is None:
        raise Refusal(RELEASE_UNSEALED, "Attestation requires a sealed release.")
    _refuse_closed_release(store, digest)
    target = grade_rank(grade)
    held = current_grade(store, digest)
    if held is None or target != grade_rank(held) + 1:
        raise Refusal(RELEASE_GRADE, "A grade is raised one step at a time.")
    if not evidence_digest:
        raise Refusal(RELEASE_EVIDENCE, "A grade cannot be raised without evidence.")
    if grade == "attested":
        if store.artifact_row(evidence_digest) is None and _stage(store, evidence_digest) is None:
            raise Refusal(RELEASE_EVIDENCE, "Attestation evidence is not retained.")
    if grade == "independently_verified":
        if actor == record["sealed_by"]:
            raise Refusal(RELEASE_VERIFIER, "Independent verification is a different principal from the sealer.")
        stage = _stage(store, evidence_digest)
        if stage is None or stage["stage"] != "verification" or stage["actor"] != actor:
            raise Refusal(RELEASE_EVIDENCE, "Independent verification needs that principal's verification record.")
        if not _verification_covers_release(store, evidence_digest, digest):
            raise Refusal(RELEASE_EVIDENCE, "Independent verification must name this release digest.")

    def change() -> dict[str, Any]:
        _refuse_closed_release(store, digest)
        try:
            store.put_release_grade(
                digest=digest,
                grade=grade,
                principal_id=actor,
                evidence_digest=evidence_digest,
                commit=False,
            )
        except sqlite3.IntegrityError as exc:
            raise Refusal(RELEASE_GRADE, "That grade is already recorded.") from exc
        return {"digest": digest, "grade": grade}

    return store._commit_with_audit(
        change,
        principal_id=actor,
        kind="release",
        tool="operator.release_attest",
        code=None,
        subject_digest=digest,
        detail_of=lambda _receipt: {"phase": "attest", "grade": grade, "evidence_digest": evidence_digest},
    )


class _ActivationHeld(Exception):
    """The active release is unchanged. Do not write a second activation."""

    def __init__(self, receipt: dict[str, Any]) -> None:
        self.receipt = receipt


def activate(store: Store, *, scope: str, digest: str, minimum_grade: str, actor: str) -> dict[str, Any]:
    if scope not in SCOPES:
        raise Refusal(INVALID_ARGUMENT, "Release scope is not a known domain.")
    record = store.get_release(digest)
    if record is None or record["scope"] != scope:
        raise Refusal(RELEASE_UNSEALED, "Activation requires a sealed release for that scope.")
    held = current_grade(store, digest)
    if held is None or grade_rank(held) < grade_rank(minimum_grade):
        raise Refusal(RELEASE_GRADE, "Activation requires the release to meet the minimum grade.")
    current = store.active_release(scope)
    if current is not None and current["digest"] == digest:
        return _same_activation(current, record, held, minimum_grade)
    if current is not None and current["digest"] != digest:
        raise Refusal(RELEASE_ACTIVE, "An active release is replaced only by supersede.")
    if store.release_closed(digest) in {"recalled", "superseded"}:
        raise Refusal(RELEASE_ACTIVE, "A recalled or superseded release cannot be activated.")

    def change() -> dict[str, Any]:
        again = store.active_release(scope)
        if again is not None and again["digest"] == digest:
            held_now = current_grade(store, digest) or held
            raise _ActivationHeld(_same_activation(again, record, held_now, minimum_grade))
        if again is not None and again["digest"] != digest:
            raise Refusal(RELEASE_ACTIVE, "An active release is replaced only by supersede.")
        if store.release_closed(digest) in {"recalled", "superseded"}:
            raise Refusal(RELEASE_ACTIVE, "A recalled or superseded release cannot be activated.")
        held_now = current_grade(store, digest)
        if held_now is None or grade_rank(held_now) < grade_rank(minimum_grade):
            raise Refusal(RELEASE_GRADE, "Activation requires the release to meet the minimum grade.")
        activated_at = store.activate_release(scope=scope, digest=digest, minimum_grade=minimum_grade, commit=False)
        return {
            "scope": scope,
            "digest": digest,
            "release_id": record["manifest"]["release_id"],
            "grade": held_now,
            "activated_at": activated_at,
            "minimum_grade": minimum_grade,
        }

    try:
        return store._commit_with_audit(
            change,
            principal_id=actor,
            kind="release",
            tool="operator.release_activate",
            code=None,
            subject_digest=digest,
            detail_of=lambda _receipt: {"phase": "activate", "scope": scope, "minimum_grade": minimum_grade},
        )
    except _ActivationHeld as unchanged:
        return unchanged.receipt


def _same_activation(
    current: dict[str, Any],
    record: dict[str, Any],
    held: str,
    minimum_grade: str,
) -> dict[str, Any]:
    if grade_rank(minimum_grade) < grade_rank(str(current["minimum_grade"])):
        raise Refusal(RELEASE_GRADE, "Activation cannot lower the minimum grade.")
    if minimum_grade != current["minimum_grade"]:
        raise Refusal(RELEASE_ACTIVE, "The active release is not re-activated.")
    return {
        "scope": current["scope"],
        "digest": current["digest"],
        "release_id": record["manifest"]["release_id"],
        "grade": held,
        "activated_at": current["activated_at"],
        "minimum_grade": current["minimum_grade"],
    }


def _stage(store: Store, identity: str) -> dict[str, Any] | None:
    return store.stage_row(identity)


def _verification_covers_release(store: Store, evidence_digest: str, release_digest: str) -> bool:
    try:
        record = json.loads(store.read_blob(evidence_digest))
    except (OSError, json.JSONDecodeError, Refusal):
        return False
    body = record.get("body") if isinstance(record, dict) else None
    return isinstance(body, dict) and body.get("release_digest") == release_digest


def affected_digests(manifest: dict[str, Any], release_digest: str) -> set[str]:
    """Release digest plus digests the members' lineage connects to it.

    Result and verification members feed the decision. Evidence is included
    only when lineage names it as an input of one of those members.
    """
    members = list(manifest["members"])
    inputs_of: dict[str, list[str]] = {}
    for item in manifest.get("lineage") or []:
        if not isinstance(item, dict) or not isinstance(item.get("identity"), str):
            continue
        raw_inputs = item.get("inputs") or []
        if isinstance(raw_inputs, list):
            inputs_of[item["identity"]] = [value for value in raw_inputs if isinstance(value, str)]
    records: list[dict[str, Any]] = []
    seen: set[str] = set()
    for member in members:
        identity = member["digest"]
        kind = "observation" if member["role"] == "evidence" else "result"
        records.append({"identity": identity, "kind": kind, "inputs": inputs_of.get(identity, [])})
        seen.add(identity)
    for identity, raw_inputs in inputs_of.items():
        if identity not in seen:
            records.append({"identity": identity, "kind": "transform", "inputs": raw_inputs})
            seen.add(identity)
    # Definitions must precede placeholders regardless of lineage order.
    for raw_inputs in inputs_of.values():
        for upstream in raw_inputs:
            if upstream not in seen:
                records.append({"identity": upstream, "kind": "observation", "inputs": []})
                seen.add(upstream)
    direct = [member["digest"] for member in members if member["role"] in {"result", "verification"}]
    if not direct:
        direct = [member["digest"] for member in members]
    records.append({"identity": release_digest, "kind": "decision", "inputs": direct})
    graph = graph_from_records(records)
    found = {release_digest}
    for identity in seen:
        hit = affected(graph, identity)
        if release_digest in hit:
            found.add(identity)
            found.update(ident for ident in hit if ident in graph)
    return found


def _notify_holders(store: Store, *, actor: str, digests: set[str], successor: str | None, kind: str) -> None:
    holders = store.retrieval_holders(digests)
    seen: set[tuple[str, str]] = set()
    for holder in holders:
        key = (holder["principal_id"], holder["session_id"])
        if key in seen:
            continue
        seen.add(key)
        store.put_release_notice(
            principal_id=holder["principal_id"],
            session_id=holder["session_id"],
            digest=holder["digest"],
            successor=successor,
            kind=kind,
            commit=False,
        )
        store._record_audit(
            principal_id=actor,
            kind="release",
            tool="operator.release_notify",
            code=None,
            subject_digest=holder["digest"],
            detail={
                "phase": kind,
                "holder": holder["principal_id"],
                "session": holder["session_id"],
                "successor": successor,
            },
        )
    for _principal, session_id in seen:
        if session_id:
            row = store.release_session(session_id)
            if row is not None and row["digest"] in digests:
                store.mark_release_sessions_stale(row["digest"], successor, commit=False)


def _unchanged_pointer(store: Store, scope: str, digest: str) -> dict[str, Any]:
    """The pointer and its closed status must still be what the caller checked."""
    again = store.active_release(scope)
    if again is None or again["digest"] != digest or store.release_closed(digest) is not None:
        raise Refusal(RELEASE_ACTIVE, "The active release changed before the write.")
    return again


def supersede(store: Store, *, scope: str, digest: str, actor: str) -> dict[str, Any]:
    current = store.active_release(scope)
    if current is None:
        raise Refusal(RELEASE_UNSEALED, "Supersession requires an active release.")
    record = store.get_release(digest)
    if record is None or record["scope"] != scope:
        raise Refusal(RELEASE_UNSEALED, "Supersession requires a sealed release for that scope.")
    if record["manifest"].get("predecessor") != current["digest"]:
        raise Refusal(RELEASE_EVIDENCE, "The successor predecessor must be the active digest.")
    held = current_grade(store, digest)
    if held is None or grade_rank(held) < grade_rank(current["minimum_grade"]):
        raise Refusal(RELEASE_GRADE, "Supersession requires the successor to meet the active minimum grade.")
    previous = store.get_release(current["digest"])
    assert previous is not None
    digests = affected_digests(previous["manifest"], current["digest"])

    def change() -> dict[str, Any]:
        again = _unchanged_pointer(store, scope, current["digest"])
        _notify_holders(store, actor=actor, digests=digests, successor=digest, kind="supersede")
        store.mark_release_closed(current["digest"], "superseded", commit=False)
        activated_at = store.activate_release(
            scope=scope,
            digest=digest,
            minimum_grade=again["minimum_grade"],
            commit=False,
        )
        return {
            "scope": scope,
            "digest": digest,
            "predecessor": current["digest"],
            "grade": held,
            "activated_at": activated_at,
            "authorizes_equipment": False,
        }

    return store._commit_with_audit(
        change,
        principal_id=actor,
        kind="release",
        tool="operator.release_supersede",
        code=None,
        subject_digest=digest,
        detail_of=lambda _receipt: {"phase": "supersede", "predecessor": current["digest"], "scope": scope},
    )


def recall(store: Store, *, scope: str, actor: str) -> dict[str, Any]:
    current = store.active_release(scope)
    if current is None:
        raise Refusal(RELEASE_UNSEALED, "Recall requires an active release.")
    record = store.get_release(current["digest"])
    assert record is not None
    digests = affected_digests(record["manifest"], current["digest"])

    def change() -> dict[str, Any]:
        _unchanged_pointer(store, scope, current["digest"])
        _notify_holders(store, actor=actor, digests=digests, successor=None, kind="recall")
        store.mark_release_closed(current["digest"], "recalled", commit=False)
        store.clear_activation(scope, commit=False)
        return {"scope": scope, "digest": current["digest"], "successor": None, "authorizes_equipment": False}

    return store._commit_with_audit(
        change,
        principal_id=actor,
        kind="release",
        tool="operator.release_recall",
        code=None,
        subject_digest=current["digest"],
        detail_of=lambda _receipt: {"phase": "recall", "scope": scope},
    )


def _require_join(store: Store, left_digest: str, right_digest: str, evidence: list[str]) -> None:
    """Preconditions for a join. Called again inside the write transaction."""
    if left_digest == right_digest:
        raise Refusal(INVALID_ARGUMENT, "A join does not collapse two identities into one.")
    if store.find_join(left_digest, right_digest) is not None:
        raise Refusal(INVALID_ARGUMENT, "That join is already authorized.")
    left = store.get_release(left_digest)
    right = store.get_release(right_digest)
    if left is None or right is None:
        raise Refusal(RELEASE_UNSEALED, "A join needs two sealed releases in different scopes.")
    if current_grade(store, left_digest) is None or current_grade(store, right_digest) is None:
        raise Refusal(RELEASE_UNSEALED, "A join needs two sealed releases. An ungraded release cannot be joined.")
    if left["scope"] == right["scope"]:
        raise Refusal(RELEASE_UNSEALED, "A join needs two sealed releases in different scopes.")
    if not evidence:
        raise Refusal(RELEASE_EVIDENCE, "A join mapping needs evidence digests.")
    left_members = {member["digest"] for member in left["manifest"]["members"]}
    right_members = {member["digest"] for member in right["manifest"]["members"]}
    for digest in evidence:
        if store.artifact_row(digest) is None and _stage(store, digest) is None:
            raise Refusal(RELEASE_EVIDENCE, "Join evidence is not retained.")
        if digest not in left_members and digest not in right_members:
            raise Refusal(RELEASE_EVIDENCE, "Join evidence must belong to the two releases.")
    # One shared member covers both. Split evidence covers both. One side does not.
    if not (set(evidence) & left_members) or not (set(evidence) & right_members):
        raise Refusal(RELEASE_EVIDENCE, "Join evidence must belong to both releases.")


def authorize_join(
    store: Store,
    *,
    left_digest: str,
    right_digest: str,
    evidence: list[str],
    actor: str,
) -> dict[str, Any]:
    _require_join(store, left_digest, right_digest, evidence)

    def change() -> dict[str, Any]:
        _require_join(store, left_digest, right_digest, evidence)
        try:
            store.put_join(
                left_digest=left_digest,
                right_digest=right_digest,
                evidence=list(evidence),
                actor=actor,
                commit=False,
            )
        except sqlite3.IntegrityError as exc:
            raise Refusal(INVALID_ARGUMENT, "That join is already authorized.") from exc
        return {
            "status": "authorized",
            "left": left_digest,
            "right": right_digest,
            "evidence": list(evidence),
            "identities_collapsed": False,
            "authorizes_equipment": False,
        }

    return store._commit_with_audit(
        change,
        principal_id=actor,
        kind="release",
        tool="operator.release_join",
        code=None,
        subject_digest=left_digest,
        detail_of=lambda _receipt: {"phase": "join", "right": right_digest, "evidence": evidence},
    )


def join_releases(store: Store, *, left_digest: str, right_digest: str) -> dict[str, Any]:
    if left_digest == right_digest:
        raise Refusal(INVALID_ARGUMENT, "A join does not collapse two identities into one.")
    mapping = store.find_join(left_digest, right_digest)
    if mapping is None:
        return {
            "status": "UNRESOLVED",
            "left": left_digest,
            "right": right_digest,
            "identities_collapsed": False,
            "authorizes_equipment": False,
        }
    return {
        "status": "joined",
        "left": mapping["left_digest"],
        "right": mapping["right_digest"],
        "evidence": mapping["evidence"],
        "identities_collapsed": False,
        "authorizes_equipment": False,
    }


def stale_pin_message(successor: object) -> str:
    if successor is None:
        return "This session is pinned to a recalled release."
    return "This session is pinned to a superseded release."


def stale_envelope(row: dict[str, Any]) -> dict[str, object]:
    return {
        "release_id": row["release_id"],
        "digest": row["digest"],
        "grade": row["grade"],
        "activated_at": row["activated_at"],
        "successor": row["successor"],
    }


def record_served_release(
    store: Store,
    *,
    principal_id: str,
    session_id: str,
    scope: str,
    served_digest: str,
    release_id: str,
    grade: str,
    activated_at: str,
    members: list[str],
) -> dict[str, Any] | None:
    """Retrievals and the session pin commit with a fresh read of the pointer.

    D25: a session pinned to a release that has since been superseded or recalled
    is stale. The read is refused and the next read stays refused until an
    operator clears it. A read with no session id is not pinned. If the pointer
    moved, that read is served from the release that is active now.
    """

    def change() -> dict[str, Any]:
        # Ownership is authoritative only under the same write transaction as
        # retrieval recording and pinning. The pre-handler check is advisory.
        session = store.release_session(session_id) if session_id else None
        if session is not None and session["principal_id"] != principal_id:
            raise Refusal(RELEASE_UNBOUND, "This session is not bound to the authenticated principal.")
        if session is not None and session["status"] == "active" and session["digest"] != served_digest:
            raise Refusal(
                RELEASE_STALE,
                "This session is not upgraded to the active release.",
                envelope={**stale_envelope(session), "successor": served_digest},
            )
        held = store.stale_session_for_principal(principal_id)
        if held is not None:
            return {
                "moved": True,
                "pinned": False,
                "holder_stale": True,
                "kind": "recall" if held.get("successor") is None else "supersede",
                "successor": held.get("successor"),
                "release_id": held.get("release_id"),
                "grade": held.get("grade"),
                "activated_at": held.get("activated_at"),
                "digest": held.get("digest"),
            }
        again = store.active_release(scope)
        closed = store.release_closed(served_digest)
        successor = None if again is None else str(again["digest"])
        moved = again is None or successor != served_digest or closed is not None
        kind = "recall" if again is None or closed == "recalled" else "supersede"
        if moved and not session_id and again is not None:
            fresh = store.get_release(str(again["digest"]))
            fresh_grade = current_grade(store, str(again["digest"])) or "sealed"
            fresh_members = [str(member["digest"]) for member in fresh["manifest"]["members"]] if fresh else []
            store.record_release_retrieval(
                principal_id=principal_id, session_id=session_id, digest=str(again["digest"]), commit=False
            )
            for member in fresh_members:
                store.record_release_retrieval(
                    principal_id=principal_id, session_id=session_id, digest=member, commit=False
                )
            return {
                "moved": True,
                "pinned": False,
                "kind": kind,
                "successor": str(again["digest"]),
                "release_id": None if fresh is None else str(fresh["manifest"]["release_id"]),
                "grade": fresh_grade,
                "activated_at": str(again["activated_at"]),
            }
        if moved and not session_id:
            return {
                "moved": True,
                "pinned": False,
                "kind": kind,
                "successor": None,
                "release_id": None,
                "grade": grade,
                "activated_at": activated_at,
            }
        if not moved:
            store.record_release_retrieval(
                principal_id=principal_id, session_id=session_id, digest=served_digest, commit=False
            )
            for member in members:
                store.record_release_retrieval(
                    principal_id=principal_id, session_id=session_id, digest=member, commit=False
                )
        if session_id and store.release_session(session_id) is None:
            store.pin_release_session(
                session_id=session_id,
                principal_id=principal_id,
                digest=served_digest,
                release_id=release_id,
                grade=grade,
                activated_at=activated_at,
                status="stale" if moved else "active",
                successor=successor if moved else None,
                commit=False,
            )
            if moved:
                store.put_release_notice(
                    principal_id=principal_id,
                    session_id=session_id,
                    digest=served_digest,
                    successor=successor,
                    kind=kind,
                    commit=False,
                )
        return {
            "moved": moved,
            "pinned": bool(session_id) and moved,
            "kind": kind,
            "successor": successor if moved else None,
            "release_id": release_id,
            "grade": grade,
            "activated_at": activated_at,
        }

    def audit_of(result: dict[str, Any]) -> dict[str, Any] | None:
        if not result["pinned"]:
            return None
        return {
            "principal_id": principal_id,
            "kind": "release",
            "tool": "operator.release_notify",
            "code": None,
            "subject_digest": served_digest,
            "detail": {
                "phase": result["kind"],
                "holder": principal_id,
                "session": session_id,
                "successor": result["successor"],
            },
        }

    result = store.run_immediate(change, audit_of)
    if result.get("holder_stale"):
        raise Refusal(
            RELEASE_STALE,
            stale_pin_message(result["successor"]),
            envelope={
                "release_id": result.get("release_id"),
                "digest": result.get("digest"),
                "grade": result.get("grade"),
                "activated_at": result.get("activated_at"),
                "successor": result["successor"],
            },
        )
    if result["pinned"]:
        raise Refusal(
            RELEASE_STALE,
            stale_pin_message(result["successor"]),
            envelope={
                "release_id": result.get("release_id") or release_id,
                "digest": result.get("digest") or served_digest,
                "grade": result.get("grade") or grade,
                "activated_at": result.get("activated_at") or activated_at,
                "successor": result["successor"],
            },
        )
    if result["moved"] and result["release_id"] is None:
        return None
    return {
        "release_id": result["release_id"],
        "digest": result["successor"] if result["moved"] else served_digest,
        "grade": result["grade"],
        "activated_at": result["activated_at"],
    }


def refuse_if_stale(store: Store, session_id: str | None, principal_id: str | None = None) -> None:
    if session_id:
        row = store.release_session(session_id)
        if row is not None and principal_id and row["principal_id"] != principal_id:
            raise Refusal(RELEASE_UNBOUND, "This session is not bound to the authenticated principal.")
        if row is not None and row["status"] == "stale":
            raise Refusal(RELEASE_STALE, stale_pin_message(row.get("successor")), envelope=stale_envelope(row))
    if principal_id:
        own = store.stale_session_for_principal(principal_id)
        if own is not None:
            raise Refusal(RELEASE_STALE, stale_pin_message(own.get("successor")), envelope=stale_envelope(own))


def clear_stale_principal(store: Store, principal_id: str, *, actor: str) -> dict[str, Any]:
    """Operator path. A stale principal is not upgraded by a later read."""

    def change() -> dict[str, Any]:
        cursor = store._db.execute(
            "DELETE FROM release_sessions WHERE principal_id = ? AND status = 'stale'",
            (principal_id,),
        )
        cleared = int(cursor.rowcount)
        if cleared == 0:
            raise Refusal(RELEASE_STALE, "That principal has no stale release session.")
        return {"principal_id": principal_id, "cleared": cleared}

    return store._commit_with_audit(
        change,
        principal_id=actor,
        kind="release",
        tool="operator.release_session_clear",
        code=None,
        subject_digest=None,
        detail_of=lambda receipt: {"phase": "session_clear", "principal_id": receipt["principal_id"]},
    )
