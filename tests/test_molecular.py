# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.thermochemical import ThermochemicalRefusal, validate_request
from tests.support import OdspTest


def _request() -> dict:
    return {
        "schema": "ciw.thermochemical-benchmark-request.v1",
        "model": "closed-thermochemical-a-to-b.v1",
        "species_order": ["A", "B"],
        "initial_concentration_mol_m3": [1.0, 0.0],
        "initial_temperature_k": 300.0,
        "bath_temperature_k": 300.0,
        "reference_temperature_k": 300.0,
        "reference_rate_s_inv": 1.0,
        "activation_energy_j_mol": 50000.0,
        "reaction_internal_energy_j_mol": -1000.0,
        "heat_capacity_j_m3_k": 1000.0,
        "heat_transfer_w_m3_k": 1.0,
        "volume_m3": 0.001,
        "time_s": 1.0,
        "solver": {"rtol": 1e-6},
    }


class MolecularTest(OdspTest):
    def test_benchmark_request_is_not_evidence(self) -> None:
        checked = validate_request(_request())
        self.assertFalse(checked["admitted_as_evidence"])
        self.assertFalse(checked["native_provider_qualified"])
        bad = _request()
        bad["initial_temperature_k"] = 50.0
        with self.assertRaises(ThermochemicalRefusal):
            validate_request(bad)
        bad = _request()
        bad["initial_temperature_k"] = float("nan")
        with self.assertRaises(ThermochemicalRefusal):
            validate_request(bad)
