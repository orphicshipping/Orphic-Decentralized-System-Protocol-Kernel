# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

from odsp.capability_map import load_families, summary_counts
from tests.support import OdspTest


class CapabilityMapTest(OdspTest):
    def test_capabilities_list_does_not_overstate_status(self) -> None:
        document = load_families()
        self.assertEqual(len(document["families"]), 10)
        listed = self.world(grants=["capabilities.list"]).facade.call("capabilities_list", {})
        self.assertEqual(listed["families"], document["families"])
        by_id = {item["id"]: item["status"] for family in listed["families"] for item in family["capabilities"]}
        self.assertEqual(by_id["materials.hoomd"], "SPECIFIED")
        self.assertEqual(by_id["data.person_collection"], "OUT-OF-SCOPE")
        self.assertEqual(by_id["software.generic_shell"], "OUT-OF-SCOPE")
        self.assertEqual(by_id["geo.rs_worker"], "IMPLEMENTED-LOCAL")
        self.assertIn("QUALIFIED", summary_counts())
        qualification = (Path(__file__).resolve().parents[1] / "docs" / "QUALIFICATION.md").read_text(encoding="utf-8")
        for family in listed["families"]:
            for item in family["capabilities"]:
                if item["status"] == "QUALIFIED":
                    self.assertIn(item["id"], qualification)
                    self.assertTrue(item["evidence"])
