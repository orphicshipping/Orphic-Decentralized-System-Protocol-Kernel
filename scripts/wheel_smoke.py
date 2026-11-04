# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Import smoke for a wheel installed without PYTHONPATH=src."""

from __future__ import annotations

from importlib.resources import files

from odsp.capability_map import load_families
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
    print("odsp wheel smoke ok")


if __name__ == "__main__":
    main()
