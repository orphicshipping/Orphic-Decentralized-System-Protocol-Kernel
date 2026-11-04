# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Final refusals. A model must not retry these as if they were transport errors."""

from __future__ import annotations


class Refusal(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        envelope: dict[str, object] | None = None,
        final: bool = True,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.final = final
        self.envelope = dict(envelope or {})

    def as_dict(self) -> dict[str, object]:
        body: dict[str, object] = {"final": self.final, "code": self.code, "message": self.message}
        for key, value in self.envelope.items():
            if key not in body:
                body[key] = value
        return body


MISSING_GRANT = "missing_grant"
DIGEST_MISMATCH = "digest_mismatch"
UNADMITTED_PLAN = "unadmitted_plan"
MODEL_SUPPLIED_PATH = "model_supplied_path"
MODEL_SUPPLIED_ENDPOINT = "model_supplied_endpoint"
WRITE_FORBIDDEN = "write_forbidden"
ACTUATION_FORBIDDEN = "actuation_forbidden"
UNTRUSTED_IDENTITY = "untrusted_identity_field"
ISOLATION_UNAVAILABLE = "isolation_unavailable"
PIN_MISMATCH = "pin_mismatch"
CLOSED_SURFACE = "closed_surface"
UNEXPECTED_ARGUMENT = "unexpected_argument"
INVALID_ARGUMENT = "invalid_argument"
NOT_FOUND = "not_found"
BINDING_REJECTED = "binding_rejected"
PRINCIPAL_MISMATCH = "principal_mismatch"
ATTEMPT_CONFLICT = "attempt_conflict"
WORKER_FAILED = "worker_failed"
NOT_A_CAPTURE = "not_a_capture"
NOT_A_RESULT = "not_a_result"
STREAM_NOT_ENABLED = "stream_transport_not_enabled"
SELF_ADMISSION_FORBIDDEN = "self_admission_forbidden"
ATTEMPT_LIMIT = "attempt_limit"
JOURNAL_UNAVAILABLE = "journal_unavailable"
INTERNAL_ERROR = "internal_error"
OUTCOME_UNKNOWN = "outcome_unknown"
STORE_UNSAFE = "store_unsafe"
STORE_BUSY = "store_busy"
PERSON_SUBJECT_FORBIDDEN = "person_subject_forbidden"
GRID_FORBIDDEN = "grid_forbidden"
DOMAIN_FORBIDDEN = "domain_forbidden"
STAGE_FORBIDDEN = "stage_forbidden"
DECISION_FORBIDDEN = "decision_forbidden"
RECOVERY_HOLD = "recovery_hold"
RELEASE_UNSEALED = "release_unsealed"
RELEASE_GRADE = "release_grade"
RELEASE_EVIDENCE = "release_evidence"
RELEASE_ALREADY_SEALED = "release_already_sealed"
RELEASE_VERIFIER = "release_verifier"
RELEASE_STALE = "release_stale"
RELEASE_UNBOUND = "release_unbound"
RELEASE_ACTIVE = "release_active"
