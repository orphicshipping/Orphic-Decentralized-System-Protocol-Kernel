# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Clearance worker entry. Execution stays blocked until the RCI checkout exists."""
from odsp.metrology_clearance import RCI_CLONE_ERROR

def main() -> int:
    raise SystemExit("BLOCKED " + RCI_CLONE_ERROR)
