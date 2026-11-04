# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Clearance worker entry. Execution stays blocked until the RCI checkout exists."""
from odsp.rci_calibration import MIRROR_LIMIT

def main() -> int:
    raise SystemExit("BLOCKED " + MIRROR_LIMIT)
