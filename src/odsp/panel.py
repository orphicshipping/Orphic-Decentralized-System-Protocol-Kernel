# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only stage views: map, graph, and timeline. Nothing here resolves a review."""

from __future__ import annotations

from typing import Any

from odsp.stages import STAGES
from odsp.store import Store

# From the pilot private operator panel: no browser reset, retry, restart,
# grant-edit, or clear-fence. Readiness does not start a container, create a
# checkpoint, or clear a hold.
_REFUSED_ACTIONS = frozenset({"clear_hold", "retry", "restart", "grant_edit", "clear_fence", "reset"})
_RUNBOOK = "Recovery release and abandon stay on the operator CLI. The panel does not call them."


def stage_rows(store: Store) -> list[dict[str, Any]]:
    return store.list_stages()


def views(store: Store) -> dict[str, Any]:
    rows = stage_rows(store)
    order = {name: index for index, name in enumerate(STAGES)}
    by_entity: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_entity.setdefault(row["entity_id"], []).append(row)
    for items in by_entity.values():
        items.sort(key=lambda item: (item["created_at"], order.get(item["stage"], 99)))
    graph = {"nodes": [], "edges": []}
    for row in rows:
        graph["nodes"].append({"id": row["identity"], "stage": row["stage"], "entity_id": row["entity_id"]})
    for entity, items in by_entity.items():
        ordered = sorted(items, key=lambda item: order.get(item["stage"], 99))
        for left, right in zip(ordered, ordered[1:]):
            graph["edges"].append({"from": left["identity"], "to": right["identity"], "entity_id": entity})
    return {
        "map": {entity: [row["stage"] for row in items] for entity, items in by_entity.items()},
        "graph": graph,
        "timeline": [
            {"entity_id": row["entity_id"], "stage": row["stage"], "at": row["created_at"], "identity": row["identity"]}
            for row in sorted(rows, key=lambda item: (item["created_at"], order.get(item["stage"], 99)))
        ],
        "resolves_reviews": False,
        "clears_holds": False,
        "retries": False,
        "edits_grants": False,
    }


def panel_action(action: str) -> dict[str, Any]:
    """Refuse a panel command that would clear a hold, retry, or edit a grant."""
    if action in _REFUSED_ACTIONS:
        return {
            "status": "refused",
            "code": "panel_action_refused",
            "action": action,
            "authorizes_execution": False,
            "clears_hold": False,
            "retries": False,
            "runbook": _RUNBOOK,
        }
    return {
        "status": "refused",
        "code": "unknown_panel_action",
        "action": action,
        "authorizes_execution": False,
        "clears_hold": False,
        "retries": False,
        "runbook": _RUNBOOK,
    }


def readiness() -> dict[str, Any]:
    """Inspect readiness. This does not start, checkpoint, authorize, or clear."""
    return {
        "status": "inspect",
        "starts_container": False,
        "creates_checkpoint": False,
        "clears_hold": False,
        "authorizes_operation": False,
        "runbook": _RUNBOOK,
    }
