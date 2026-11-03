# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hash-chained audit records over the existing journal.

Adapted from the pilot src/ciw/audit_chain.py append path (lines 314-379 at
34361b98). The chain does not store request bodies, credentials, or exception
text. The host journal remains the SQLite row plus the JSONL line; this module
only links those lines. O_NOFOLLOW is mandatory at the call site. There is no
silent fallback.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from odsp.canonical import canonical_bytes

GENESIS = hashlib.sha256(b"odsp.audit-chain.v1").hexdigest()


class AuditChainError(ValueError):
    pass


def link_event(event: dict[str, Any], previous_hash: str) -> dict[str, Any]:
    body = dict(event)
    body["previous_hash"] = previous_hash
    body.pop("record_hash", None)
    linked = dict(body)
    linked["record_hash"] = hashlib.sha256(canonical_bytes(body)).hexdigest()
    return linked


def verify_lines(lines: list[str]) -> str:
    previous = GENESIS
    for line in lines:
        event = json.loads(line)
        if event.get("previous_hash") != previous:
            raise AuditChainError("audit hash chain is broken")
        body = {key: value for key, value in event.items() if key != "record_hash"}
        digest = hashlib.sha256(canonical_bytes(body)).hexdigest()
        if digest != event.get("record_hash"):
            raise AuditChainError("audit record hash mismatch")
        previous = digest
    return previous
