# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path

from odsp.projection import held_projection
from tests.support import OdspTest


class CharterProjectionTest(OdspTest):
    def test_test_conditions_keep_their_own_identity_and_the_decision_stays_open(self) -> None:
        case = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/example/material-substitution.json").read_text())
        projection = held_projection(case)
        roles = [item["role"] for item in projection["records"]]
        self.assertEqual(
            roles,
            [
                "measured_property",
                "test_conditions",
                "design_tolerance",
                "supplier_lot",
                "facility_capability",
                "route_exposure",
            ],
        )
        measured = projection["records"][0]
        conditions = projection["records"][1]
        self.assertNotEqual(measured["identity"], conditions["identity"])
        self.assertEqual(conditions["unit"], "K")
        self.assertIsNone(conditions["clock"])
        self.assertNotEqual(conditions["clock"], measured["clock"])
        self.assertFalse(projection["pending_decision"]["written"])
        self.assertEqual(projection["pending_decision"]["owner"], "operator")
        self.assertFalse(projection["authorizes_action"])
        self.assertTrue(projection["conflicts"])
