# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import math
from pathlib import Path

import odsp.thermochemical_benchmark as thermo
from odsp.fluid_molecular_contract import example_request, validate_request
from odsp.fluid_molecular_reference import reference_state
from odsp.free_energy_math import gaussian_reference
from odsp.reaction_contract import reference
from tests.support import OdspTest


class W5PortTest(OdspTest):
    def test_thermochemical_reference_values(self) -> None:
        raw = json.loads((Path(__file__).resolve().parents[1] / "tests/fixtures/pilot/materials-thermochemistry.json").read_text())
        checked = thermo.validate_request(raw)
        self.assertEqual(thermo._rate(checked, 300), 0.1)
        expected = 0.1 * math.exp(20000 / thermo.R_J_MOL_K * (1 / 300 - 1 / 310))
        self.assertEqual(thermo._rate(checked, 310), expected)
        report = thermo.make_report(raw)
        self.assertFalse(report["authority"]["physical_validation"])
        self.assertLess(report["balance_metrics"]["energy_balance_max_abs_j"], 1e-6)
        zero = dict(raw)
        zero["activation_energy_j_mol"] = 0
        simulated = thermo.simulate(zero)
        comparison = thermo.compare_trajectories(zero, simulated["trajectory"], thermo.constant_rate_reference(zero))
        self.assertTrue(comparison["within_policy"])

    def test_molecular_reaction_and_free_energy_references(self) -> None:
        state = reference_state(validate_request(example_request()))
        self.assertGreater(state["minimum_separation_reduced"], 0.85)
        self.assertTrue(math.isfinite(state["total_energy_reduced"]))
        self.assertFalse(state["native_provider_qualified"])
        analytic = reference(
            {
                "model": "closed-isothermal-a-to-b.v1",
                "species_order": ["A", "B"],
                "initial_concentration_mol_m3": [1.0, 0.0],
                "rate_constant_s_inv": 1.0,
                "time_s": [0.0, math.log(2)],
            }
        )
        self.assertAlmostEqual(analytic["concentration_mol_m3"][1][0], 0.5, delta=1e-12)
        posterior = gaussian_reference(
            prior_mean=[0.0, 0.0],
            prior_covariance=[[1.0, 0.0], [0.0, 1.0]],
            observation=1.0,
            observation_row=[1.0, 0.0],
            observation_variance=1.0,
        )
        self.assertAlmostEqual(posterior["mean"][0], 0.5, delta=1e-12)
        self.assertAlmostEqual(posterior["mean"][1], 0.0, delta=1e-12)
        self.assertFalse(posterior["native_provider_qualified"])
