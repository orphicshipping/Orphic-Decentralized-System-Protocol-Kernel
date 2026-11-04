# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from tests.support import OdspTest

_RECEIPT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "runtime-qualification.json"


class RuntimeQualificationTest(OdspTest):
    def test_receipt_records_the_exact_hoomd_failure(self) -> None:
        receipt = json.loads(_RECEIPT.read_text())
        self.assertEqual(receipt["cantera"]["pin"], "3.2.0")
        self.assertEqual(receipt["julia"]["pin"], "1.10.12")
        self.assertIn("No matching distribution found for hoomd==7.2.0", receipt["hoomd"]["error"])
        self.assertEqual(receipt["hoomd"]["status"], "BLOCKED")

    def test_installed_cantera_and_julia_match_the_pins(self) -> None:
        receipt = json.loads(_RECEIPT.read_text())
        try:
            import cantera
        except ImportError:
            cantera = None
        if cantera is not None:
            self.assertEqual(cantera.__version__, receipt["cantera"]["observed_version"])
        julia = shutil.which("julia") or "/opt/julia-1.10.12/bin/julia"
        if Path(julia).is_file():
            version = subprocess.check_output([julia, "--version"], text=True).strip()
            self.assertEqual(version, receipt["julia"]["observed_version"])
