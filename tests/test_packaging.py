# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from importlib.resources import files

from odsp.capability_map import load_families
from odsp.pins import pin_index
from tests.support import OdspTest


class PackagingTest(OdspTest):
    def test_pins_and_families_load_from_package_data(self) -> None:
        packaged = files("odsp")
        self.assertTrue(packaged.joinpath("pins.json").is_file())
        self.assertTrue(packaged.joinpath("families.json").is_file())
        self.assertIn("physical.covariance_propagate@1.0.1", pin_index())
        self.assertEqual(len(load_families()["families"]), 10)
        source = packaged.joinpath("capability_map.py").read_text(encoding="utf-8")
        self.assertNotIn("parents[2]", source)
