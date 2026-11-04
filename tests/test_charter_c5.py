# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.gaugelink import (
    ARM_SBC,
    LIVE_BLOCKED,
    NATIVE_SP1,
    PHYSICAL_CLOCKS,
    PRODUCTION_TRANSPORT,
    project_sample,
    scalar_study,
)
from tests.support import OdspTest


class CharterGaugeLinkTest(OdspTest):
    def test_a_flagged_sample_is_withheld_instead_of_being_averaged_away(self) -> None:
        clean = {"value": 10.0, "quality_flags": [], "identity": "clean"}
        flagged = {"value": 999.0, "quality_flags": ["vendor-x"], "identity": "flagged"}
        raw_clean = b'{"identity":"clean","value":10.0}'
        raw_flagged = b'{"identity":"flagged","quality_flags":["vendor-x"],"value":999.0}'
        study = scalar_study([clean, flagged], originals=[raw_clean, raw_flagged])
        self.assertEqual(study["code"], "quality_flags_require_review")
        self.assertIsNone(study["mean"])
        self.assertFalse(study["authorizes_execution"])
        held = study["samples"][1]
        self.assertEqual(held["code"], "quality_flags_require_review")
        self.assertEqual(held["value"], 999.0)
        self.assertEqual(held["quality_flags"], ["vendor-x"])
        self.assertEqual(held["identity"], "flagged")
        self.assertEqual(held["original_bytes"], raw_flagged)
        self.assertFalse(held["included_in_mean"])
        self.assertIn("named, authorized device", LIVE_BLOCKED)
        self.assertEqual(study["live"], LIVE_BLOCKED)
        self.assertTrue(study["physical_clocks"].startswith("BLOCKED"))
        self.assertEqual(study["physical_clocks"], PHYSICAL_CLOCKS)
        self.assertEqual(study["arm_sbc"], ARM_SBC)
        self.assertEqual(study["production_transport"], PRODUCTION_TRANSPORT)
        self.assertEqual(study["native_sp1"], NATIVE_SP1)
        clear = scalar_study([clean], originals=[raw_clean])
        self.assertEqual(clear["mean"], 10.0)
        self.assertEqual(clear["samples"][0]["quality_note"], "No flags declared")
        self.assertFalse(clear["authorizes_execution"])

    def test_a_study_refuses_a_sample_without_its_own_bytes(self) -> None:
        samples = [
            {"value": 10.0, "quality_flags": [], "identity": "a"},
            {"value": 20.0, "quality_flags": [], "identity": "b"},
        ]
        study = scalar_study(samples, originals=[b"a"])
        self.assertEqual(study["status"], "refused")
        self.assertEqual(study["code"], "invalid_argument")
        self.assertEqual(study["samples"], [])
        self.assertNotIn("mean", study)

    def test_a_sample_needs_a_flag_list_and_original_bytes(self) -> None:
        flags = project_sample({"value": 1.0, "quality_flags": "vendor-x", "identity": "x"}, original=b"raw")
        self.assertEqual(flags["status"], "refused")
        self.assertEqual(flags["code"], "invalid_argument")
        self.assertEqual(flags["samples"], [])
        raw = project_sample({"value": 1.0, "quality_flags": [], "identity": "x"}, original="raw")  # type: ignore[arg-type]
        self.assertEqual(raw["status"], "refused")
        self.assertEqual(raw["code"], "invalid_argument")
        self.assertEqual(raw["samples"], [])
