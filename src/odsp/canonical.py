# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Canonical JSON and content digests.

The isolated instrument repeats this encoding. tests/test_canonical.py locks the two
copies together. Do not change one without the other.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

DIGEST_RE = r"sha256:[0-9a-f]{64}"


def canonical_bytes(obj: Any) -> bytes:
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
        allow_nan=False,
    ).encode("utf-8")


def sha256_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def digest_of(obj: Any) -> str:
    return sha256_digest(canonical_bytes(obj))
