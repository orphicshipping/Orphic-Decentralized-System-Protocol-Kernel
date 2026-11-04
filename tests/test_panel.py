# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from odsp.operator import main
from tests.support import OdspTest


class PanelTest(OdspTest):
    def test_panel_views_are_read_only(self) -> None:
        world = self.world(grants=["capabilities.list"])
        grants = frozenset({"stage.evidence", "stage.result", "operator.review_resolve"})
        world.store.retain_stage(
            "evidence",
            "entity-9",
            {"schema": "odsp.geographic_capture.v1", "record_type": "evidence"},
            actor="operator.local",
            grants=grants,
        )
        world.store.retain_stage(
            "result",
            "entity-9",
            {"schema": "odsp.computation_result.v1", "record_type": "result", "value": 1},
            actor="operator.local",
            grants=grants,
        )
        output = world.root / "panel.json"
        code = main(
            ["panel", "--policy", str(world.policy_path), "--evidence-root", str(world.store.root), "--output", str(output)]
        )
        self.assertEqual(code, 0)
        document = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(document["map"]["entity-9"], ["evidence", "result"])
        self.assertEqual(len(document["graph"]["edges"]), 1)
        self.assertEqual([item["stage"] for item in document["timeline"]], ["evidence", "result"])
        self.assertFalse(document["resolves_reviews"])
        html = world.root / "reviews.html"
        self.assertEqual(
            main(["review-view", "--policy", str(world.policy_path), "--evidence-root", str(world.store.root), "--output", str(html)]),
            0,
        )
        text = html.read_text(encoding="utf-8")
        self.assertIn("Stage chain", text)
        self.assertNotIn("<form", text)

    def test_review_view_escapes_markup_without_private_store_access(self) -> None:
        world = self.world(grants=["capabilities.list"])
        world.store.put_review(
            review_id="rev<1>&2",
            principal_id="model.survey",
            subject_digest="sha256:" + "ab" * 32,
            note="held",
        )
        world.store.retain_stage(
            "evidence",
            "ent<&>",
            {"schema": "odsp.geographic_capture.v1", "record_type": "evidence"},
            actor="operator.local",
            grants=frozenset({"stage.evidence"}),
        )
        html = world.root / "reviews.html"
        self.assertEqual(
            main(["review-view", "--policy", str(world.policy_path), "--evidence-root", str(world.store.root), "--output", str(html)]),
            0,
        )
        text = html.read_text(encoding="utf-8")
        self.assertIn("rev&lt;1&gt;&amp;2", text)
        self.assertIn("ent&lt;&amp;&gt;", text)
        self.assertNotIn("rev<1>", text)
        self.assertNotIn("ent<&>", text)
        self.assertNotIn("store._db", text)
