# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

from odsp import projection
from odsp.canonical import canonical_bytes, sha256_digest
from odsp.projection import held_projection
from tests.support import OdspTest


def _case() -> dict:
    return json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/example/material-substitution.json").read_text())


def _measured_identity(body: dict) -> str:
    return sha256_digest(canonical_bytes({"role": "measured_property", "body": body}))


class CharterProjectionTest(OdspTest):
    def test_test_conditions_keep_their_own_identity_and_the_decision_stays_open(self) -> None:
        case = _case()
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

    def test_the_measured_property_identity_excludes_test_conditions(self) -> None:
        case = _case()
        result = held_projection(case)
        full = dict(case["measured_property"])
        self.assertIn("test_conditions", full)
        bare = dict(full)
        bare.pop("test_conditions")
        self.assertNotIn("test_conditions", bare)
        measured = result["records"][0]["identity"]
        self.assertEqual(measured, _measured_identity(bare))
        self.assertNotEqual(measured, _measured_identity(full))

    def test_collapsed_stage_identities_are_refused(self) -> None:
        real = projection._identify

        def collapsed(role: str, body: dict) -> dict:
            item = real(role, body)
            item["identity"] = "sha256:" + "ab" * 32
            return item

        with patch.object(projection, "_identify", collapsed):
            with self.assertRaises(ValueError) as caught:
                projection.held_projection(_case())
        self.assertEqual(str(caught.exception), "stage records collapsed to one identity")
