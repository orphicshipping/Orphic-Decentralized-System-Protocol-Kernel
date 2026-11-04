# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Isothermal A to B reference. Adapted from the pilot reaction_contract.reference.

Cantera and Julia are not invoked. The closed form is the pinned reference.
"""

from __future__ import annotations

import math
from copy import deepcopy
from typing import Any

MODEL = "closed-isothermal-a-to-b.v1"
CANTERA_PIN = "3.2.0"
JULIA_PIN = "1.10.12"


def reference(payload: dict[str, Any]) -> dict[str, Any]:
    if payload.get("model") != MODEL:
        raise ValueError("Unsupported reaction model")
    order = payload["species_order"]
    if order not in (["A", "B"], ["B", "A"]):
        raise ValueError("species order")
    initial = dict(zip(order, payload["initial_concentration_mol_m3"]))
    a0, b0, rate = initial["A"], initial["B"], payload["rate_constant_s_inv"]
    concentrations = []
    rates = []
    for time in payload["time_s"]:
        a = a0 * math.exp(-rate * time)
        row = {"A": a, "B": b0 - a0 * math.expm1(-rate * time)}
        produced = {"A": -rate * a, "B": rate * a}
        concentrations.append([row[name] for name in order])
        rates.append([produced[name] for name in order])
    return {
        "model": MODEL,
        "species_order": deepcopy(order),
        "time_s": list(payload["time_s"]),
        "concentration_mol_m3": concentrations,
        "production_rate_mol_m3_s": rates,
        "native_provider_qualified": False,
        "cantera_pin": CANTERA_PIN,
        "julia_pin": JULIA_PIN,
    }
