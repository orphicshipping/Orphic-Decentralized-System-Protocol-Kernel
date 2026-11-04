# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import smoke for a wheel installed without PYTHONPATH=src."""

from __future__ import annotations

from importlib.resources import files

import odsp.coordinator
from odsp.capability_map import load_families
from odsp.coordinator.service import Coordinator
from odsp.pins import pin_index


def main() -> None:
    packaged = files("odsp")
    if not packaged.joinpath("pins.json").is_file():
        raise SystemExit("pins.json is not package data")
    if not packaged.joinpath("families.json").is_file():
        raise SystemExit("families.json is not package data")
    if "physical.covariance_propagate@1.0.1" not in pin_index():
        raise SystemExit("pin index did not load")
    if len(load_families()["families"]) != 10:
        raise SystemExit("families did not load")
    if odsp.coordinator.__name__ != "odsp.coordinator" or Coordinator.__name__ != "Coordinator":
        raise SystemExit("coordinator service did not import")
    print("odsp wheel smoke ok")


if __name__ == "__main__":
    main()
