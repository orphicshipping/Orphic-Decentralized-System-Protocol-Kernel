# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read-only stage views: map, graph, and timeline. Nothing here resolves a review."""

from __future__ import annotations

from typing import Any

from odsp.stages import STAGES
from odsp.store import Store


def stage_rows(store: Store) -> list[dict[str, Any]]:
    rows = store._db.execute(
        "SELECT identity, stage, entity_id, grant_name, actor, created_at FROM stages ORDER BY created_at, identity"
    ).fetchall()
    return [dict(row) for row in rows]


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
    }
