# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only provenance over retained records.

Edges run observation → transform → instrument → result → decision.
A changed source digest names the results and decisions that depend on it.
A cycle is refused. This module does not write the store.
"""

from __future__ import annotations

from typing import Any

from odsp.refusals import INVALID_ARGUMENT, Refusal

KINDS = frozenset({"observation", "transform", "instrument", "result", "decision"})
_AFFECTED = frozenset({"result", "decision"})


def graph_from_records(records: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Index retained records by identity. Refuse a cycle or a malformed record."""
    nodes: dict[str, dict[str, Any]] = {}
    for record in records:
        if not isinstance(record, dict):
            raise Refusal(INVALID_ARGUMENT, "A provenance record must be an object.")
        identity = record.get("identity")
        kind = record.get("kind")
        inputs = record.get("inputs", [])
        if not isinstance(identity, str) or not identity.startswith("sha256:") or len(identity) != 71:
            raise Refusal(INVALID_ARGUMENT, "A provenance record needs a sha256 identity.")
        if kind not in KINDS:
            raise Refusal(INVALID_ARGUMENT, "A provenance kind is not observation, transform, instrument, result, or decision.")
        if not isinstance(inputs, list) or any(not isinstance(item, str) for item in inputs):
            raise Refusal(INVALID_ARGUMENT, "Provenance inputs must be digests.")
        if identity in nodes:
            raise Refusal(INVALID_ARGUMENT, "A provenance identity is repeated.")
        nodes[identity] = {"identity": identity, "kind": kind, "inputs": list(inputs)}
    _refuse_cycle(nodes)
    return nodes


def affected(nodes: dict[str, dict[str, Any]], source_digest: str) -> frozenset[str]:
    """Results and decisions that transitively depend on source_digest."""
    dependents: dict[str, list[str]] = {identity: [] for identity in nodes}
    for identity, node in nodes.items():
        for item in node["inputs"]:
            dependents.setdefault(item, []).append(identity)
    seen: set[str] = set()
    stack = [source_digest]
    while stack:
        current = stack.pop()
        for child in dependents.get(current, []):
            if child in seen:
                continue
            seen.add(child)
            stack.append(child)
    return frozenset(
        identity for identity in seen if nodes.get(identity, {}).get("kind") in _AFFECTED
    )


def _refuse_cycle(nodes: dict[str, dict[str, Any]]) -> None:
    color: dict[str, int] = {}

    def walk(identity: str) -> None:
        state = color.get(identity, 0)
        if state == 1:
            raise Refusal(INVALID_ARGUMENT, "Provenance records contain a cycle.")
        if state == 2:
            return
        color[identity] = 1
        node = nodes.get(identity)
        if node is not None:
            for item in node["inputs"]:
                walk(item)
        color[identity] = 2

    for identity in nodes:
        walk(identity)
