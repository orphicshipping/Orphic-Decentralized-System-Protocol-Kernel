# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Declared order properties. An operation is not commutative unless it is listed.

These frozensets are the declaration a test compares with a measured digest.
The digest functions do not read them. Lie groups, topology, and fuzzy sets
are not part of this kernel.
"""

from __future__ import annotations

# Canonical object digests sort keys, so input key order does not change the digest.
ORDER_INDEPENDENT = frozenset({"canonical_object", "coordinator_request_digest"})

# These identities include a sequence. Reordering the sequence changes the digest.
ORDER_SENSITIVE = frozenset({"stage_citation_order"})


def declared_order(name: str) -> str:
    """Return ``independent`` or ``sensitive`` for a declared operation."""
    if name in ORDER_INDEPENDENT and name in ORDER_SENSITIVE:
        raise ValueError(f"{name} cannot be both order-independent and order-sensitive.")
    if name in ORDER_INDEPENDENT:
        return "independent"
    if name in ORDER_SENSITIVE:
        return "sensitive"
    raise KeyError(name)
