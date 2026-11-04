# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path

from odsp.projection import held_projection
from tests.support import OdspTest


class ProjectionTest(OdspTest):
    def test_example_substitution_holds_conflicts_for_the_operator(self) -> None:
        case = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/example/material-substitution.json").read_text())
        projection = held_projection(case)
        self.assertEqual(len(projection["records"]), 6)
        self.assertEqual(len({item["identity"] for item in projection["records"]}), 6)
        operational = [item for item in projection["records"] if item["role"] != "test_conditions"]
        self.assertEqual(len({item["clock"] for item in operational}), 5)
        self.assertTrue(projection["conflicts"])
        self.assertEqual(projection["conflicts"][0]["kind"], "property_below_tolerance")
        self.assertFalse(projection["pending_decision"]["written"])
        self.assertFalse(projection["authorizes_action"])
        self.assertEqual(projection["label"], "example data")
