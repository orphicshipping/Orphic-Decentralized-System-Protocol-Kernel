# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Independent force-shifted Lennard-Jones pair state.

Adapted from the pilot fluid_molecular_reference.independent_pair_state.
No Verlet provider is called. NumPy is not used.
"""

from __future__ import annotations

import math
from typing import Any

from odsp.fluid_molecular_contract import MIN_SEPARATION, validate_request

REFERENCE_ID = "independent_scalar_radial_derivative_force_shifted_lj.v1"


def independent_pair_state(model: dict[str, Any], positions: list[list[float]], velocities: list[list[float]]) -> dict[str, Any]:
    count = len(positions)
    box = model["box_length_reduced"]
    cutoff = model["cutoff_reduced"]
    force = [[0.0, 0.0, 0.0] for _ in range(count)]
    potential = virial = 0.0
    minimum = math.inf
    phi_c = 4.0 / cutoff ** 12 - 4.0 / cutoff ** 6
    derivative_c = -48.0 / cutoff ** 13 + 24.0 / cutoff ** 7
    for i in range(count):
        for j in range(i):
            delta = [positions[i][d] - positions[j][d] for d in range(3)]
            delta = [value - box * math.floor(value / box + 0.5) for value in delta]
            radius = math.sqrt(sum(value * value for value in delta))
            minimum = min(minimum, radius)
            if radius < MIN_SEPARATION:
                raise ValueError("Independent molecular reference left the hard overlap domain")
            if radius >= cutoff:
                continue
            phi = 4.0 / radius ** 12 - 4.0 / radius ** 6
            derivative = -48.0 / radius ** 13 + 24.0 / radius ** 7 - derivative_c
            potential += phi - phi_c - (radius - cutoff) * derivative_c
            for d in range(3):
                component = -derivative * delta[d] / radius
                force[i][d] += component
                force[j][d] -= component
                virial += delta[d] * component
    kinetic = 0.5 * sum(component * component for row in velocities for component in row)
    return {
        "reference_id": REFERENCE_ID,
        "forces_reduced": force,
        "kinetic_energy_reduced": kinetic,
        "potential_energy_reduced": potential,
        "total_energy_reduced": kinetic + potential,
        "minimum_separation_reduced": minimum,
        "native_provider_qualified": False,
    }


def reference_state(request: dict[str, Any]) -> dict[str, Any]:
    checked = validate_request(request)
    model = checked["model"]
    return independent_pair_state(model, model["positions_reduced"], model["velocities_reduced"])
