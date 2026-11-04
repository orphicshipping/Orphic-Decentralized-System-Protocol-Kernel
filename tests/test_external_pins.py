# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from importlib.resources import files

from odsp.covariance_workflow import execute_covariance
from odsp.rci_calibration import calibrate_linear
from odsp.rs_operations import validate_pin
from odsp.rs_raster import synthetic_qualification_scene
from odsp.scientific_state import project_state
from tests.support import OdspTest


class ExternalPinTest(OdspTest):
    def test_renames_are_flagged_and_the_ported_kernels_match_the_mirrors(self) -> None:
        raw = json.loads(files("odsp").joinpath("pins.json").read_text(encoding="utf-8"))
        renamed = {item["id"]: item for item in raw["external_repositories"]}
        self.assertEqual(renamed["rci"]["repository"], "orphicsystems/Notations-Metrology-Adapter")
        self.assertEqual(renamed["rci"]["previous"], "atomtrapping/Notations-Metrology-Adapter")
        self.assertTrue(renamed["rci"]["flagged"])
        self.assertEqual(renamed["jspt"]["revision"], "d910f5a1d7f6dd5f2dd87dfca66990f714f97b18")
        self.assertEqual(renamed["gsc.rs"]["previous"], "giasonpooni/Geospatial-Systems-Compiler")
        self.assertTrue(all(item["flagged"] is True for item in renamed.values()))
        self.assertNotIn("Repository not found", files("odsp").joinpath("rs_operations.py").read_text(encoding="utf-8"))
        reconcile = next(item for item in raw["instruments"] if item["name"] == "geo.control_reconcile")
        self.assertEqual(reconcile["id"], "geo.control_reconcile@1.0.1")
        self.assertEqual(reconcile["version"], "1.0.1")
        self.assertTrue(reconcile["flagged"])
        self.assertEqual(
            reconcile["source_sha256"],
            "a69aa21e035555fe167428c8aaa34c49e63876321c51b7b551023f763554e522",
        )

        calibrated = calibrate_linear(
            [1000.0],
            scale=0.01,
            zero=0.0,
            raw_min=0.0,
            raw_max=2500.0,
            sigma=0.02,
            parameter_covariance=[[1e-10, 1e-7], [1e-7, 0.04]],
            raw_covariance=[[0.25]],
        )
        self.assertEqual(calibrated["values"], [10.0])
        self.assertAlmostEqual(calibrated["output_covariance"][0][0], 0.000527, delta=1e-15)
        self.assertFalse(calibrated["authorizes_admission"])
        state = project_state(
            {
                "instrument": "org.notationsystems.rci",
                "data": {
                    "raws": [1000.0],
                    "raw_covariance": [[0.25]],
                    "calibration": {
                        "scale": 0.01,
                        "zero": 0.0,
                        "raw_min": 0.0,
                        "raw_max": 2500.0,
                        "sigma": 0.02,
                        "parameter_covariance": [[1e-10, 1e-7], [1e-7, 0.04]],
                    },
                },
            },
            stage="output_covariance",
            entity_id="bench-displacement-01",
        )
        self.assertTrue(state["executed_provider"])
        self.assertEqual(state["mean"], [10.0])

        pushed = execute_covariance({"jacobian": [[1.0, 0.0], [0.0, 2.0]], "covariance": [[0.25, 0.0], [0.0, 0.01]]})
        self.assertEqual(pushed["matrix"], [[0.25, 0.0], [0.0, 0.04]])
        self.assertEqual(pushed["revision"], renamed["jspt"]["revision"])

        index = synthetic_qualification_scene()
        self.assertEqual(index["valid_count"], 13)
        self.assertEqual(index["excluded_counts"], {"nodata": 1, "quality_mask": 1, "nonfinite_input": 0, "zero_denominator": 1, "nonfinite_result": 0})
        self.assertAlmostEqual(index["mean"], 6 / 13, delta=1e-15)
        self.assertEqual([value is None for value in index["values"][:5]], [False, False, True, True, True])
        self.assertAlmostEqual(index["values"][0], 0.5, delta=1e-14)
        self.assertEqual(index["values"][1], 0.0)
        self.assertTrue(all(abs(value - 0.5) <= 1e-14 for value in index["values"][5:]))
        shifted = synthetic_qualification_scene(offset=-0.05)
        self.assertAlmostEqual(shifted["values"][0], 2 / 3, delta=1e-15)
        self.assertEqual(shifted["values"][2], 0.0)
        pin = validate_pin(
            {
                "repository": "orphicsystems/Notations-FrameMapper-RunTime",
                "revision": "056dd42cce3131d772273aa41ad232e79ac3e729",
                "source_root": "tools/ciw-rs",
                "operations": ["rs.scene.inspect.v1", "rs.index.ndvi.v1"],
                "admission": "not_performed",
                "release": "not_performed",
            }
        )
        self.assertEqual(pin["worker"], "declared_window")
        self.assertNotIn("error", pin)
