# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request check for the pilot thermochemical benchmark.

The bounds are the pilot src/ciw/thermochemical_benchmark.py constants
(model closed-thermochemical-a-to-b.v1, temperature 200–1000 K). The RK4
integrator is not ported. Cantera, Julia, and HOOMD are not run. A result of
this check is not canonical evidence.
"""

from __future__ import annotations

from typing import Any

MODEL = "closed-thermochemical-a-to-b.v1"
REQUEST_SCHEMA = "ciw.thermochemical-benchmark-request.v1"
TEMPERATURE_RANGE_K = (200.0, 1000.0)
FIELDS = {
    "schema",
    "model",
    "species_order",
    "initial_concentration_mol_m3",
    "initial_temperature_k",
    "bath_temperature_k",
    "reference_temperature_k",
    "reference_rate_s_inv",
    "activation_energy_j_mol",
    "reaction_internal_energy_j_mol",
    "heat_capacity_j_m3_k",
    "heat_transfer_w_m3_k",
    "volume_m3",
    "time_s",
    "solver",
}


class ThermochemicalRefusal(ValueError):
    pass


def _number(value: object, lower: float, upper: float, name: str) -> float:
    if type(value) not in (int, float):
        raise ThermochemicalRefusal(f"{name}: expected a finite number")
    number = float(value)
    if number != number or number in (float("inf"), float("-inf")) or not lower <= number <= upper:
        raise ThermochemicalRefusal(f"{name}: outside [{lower}, {upper}]")
    return number


def validate_request(request: Any) -> dict[str, Any]:
    if not isinstance(request, dict) or set(request) != FIELDS:
        raise ThermochemicalRefusal("request fields are not the benchmark set")
    if request["schema"] != REQUEST_SCHEMA or request["model"] != MODEL:
        raise ThermochemicalRefusal("unsupported thermochemical model")
    if request["species_order"] != ["A", "B"]:
        raise ThermochemicalRefusal("species_order must be A then B")
    low, high = TEMPERATURE_RANGE_K
    for name in ("initial_temperature_k", "bath_temperature_k", "reference_temperature_k"):
        _number(request[name], low, high, name)
    _number(request["reference_rate_s_inv"], 0.0, 1e6, "reference_rate_s_inv")
    _number(request["volume_m3"], 1e-9, 1e6, "volume_m3")
    _number(request["time_s"], 0.0, 1e6, "time_s")
    concentrations = request["initial_concentration_mol_m3"]
    if not isinstance(concentrations, list) or len(concentrations) != 2:
        raise ThermochemicalRefusal("initial concentrations must be A and B")
    for item in concentrations:
        _number(item, 0.0, 1e6, "concentration")
    return {
        "schema": REQUEST_SCHEMA,
        "model": MODEL,
        "admitted_as_evidence": False,
        "native_provider_qualified": False,
    }
