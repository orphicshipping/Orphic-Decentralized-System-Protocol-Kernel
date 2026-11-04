# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.refusals import INVALID_ARGUMENT, Refusal
from odsp.stages import prepare_stage
from tests.support import OdspTest


class CharterStageTest(OdspTest):
    def test_a_stage_cannot_name_a_principal_or_select_a_pin(self) -> None:
        body = {
            "schema": "odsp.geographic_capture.v1",
            "record_type": "evidence",
            "principal": "model.survey",
        }
        with self.assertRaises(Refusal) as named:
            prepare_stage("evidence", "entity-1", body, actor="operator.duty", grants={"stage.evidence"})
        self.assertEqual(named.exception.code, INVALID_ARGUMENT)
        pinned = {**body, "principal": "place"}
        del pinned["principal"]
        pinned["repository"] = "pilot"
        with self.assertRaises(Refusal) as selected:
            prepare_stage("evidence", "entity-1", pinned, actor="operator.duty", grants={"stage.evidence"})
        self.assertEqual(selected.exception.code, INVALID_ARGUMENT)
        clean = {"schema": "odsp.geographic_capture.v1", "record_type": "evidence"}
        prepared = prepare_stage("evidence", "entity-1", clean, actor="operator.duty", grants={"stage.evidence"})
        self.assertTrue(prepared["identity"].startswith("sha256:"))
        self.assertEqual(prepared["grant"], "stage.evidence")
