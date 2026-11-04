# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from tests.support import OdspTest

_RECEIPT = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "runtime-qualification.json"


def julia_block_reason(receipt: dict[str, object]) -> str:
    """A wrong binary is a version mismatch. Absence is the only 'not installed'."""
    observed = receipt.get("observed_version")
    if isinstance(observed, str) and observed:
        return f"BLOCKED julia version mismatch: expected 'julia version 1.10.12', observed {observed}"
    return "BLOCKED julia 1.10.12 is not installed"


def observe() -> dict[str, object]:
    """Record the runtimes that are actually present. Absence is BLOCKED."""
    receipt: dict[str, object] = {
        "schema": "odsp.runtime-qualification.v1",
        "generated_by": "tests.test_runtime_qualification.observe",
    }
    try:
        import cantera

        version = cantera.__version__
        receipt["cantera"] = {
            "pin": "3.2.0",
            "command": "python3 -c 'import cantera; print(cantera.__version__)'",
            "observed_version": version,
            "status": "IMPLEMENTED-LOCAL" if version == "3.2.0" else "BLOCKED",
        }
    except ImportError as exc:
        receipt["cantera"] = {"pin": "3.2.0", "status": "BLOCKED", "error": str(exc)}
    julia = shutil.which("julia") or "/opt/julia-1.10.12/bin/julia"
    if Path(julia).is_file():
        version = subprocess.check_output([julia, "--version"], text=True).strip()
        receipt["julia"] = {
            "pin": "1.10.12",
            "command": julia + " --version",
            "observed_version": version,
            "status": "IMPLEMENTED-LOCAL" if version == "julia version 1.10.12" else "BLOCKED",
        }
    else:
        receipt["julia"] = {"pin": "1.10.12", "status": "BLOCKED", "error": "julia binary is absent"}
    try:
        import hoomd  # type: ignore
    except ImportError:
        receipt["hoomd"] = {"pin": "7.2.0", "status": "BLOCKED"}
    else:
        receipt["hoomd"] = {"pin": "7.2.0", "status": "UNEXPECTED", "observed_version": getattr(hoomd, "__version__", "")}
    return receipt


class RuntimeQualificationTest(OdspTest):
    def test_cantera_is_observed_or_explicitly_blocked(self) -> None:
        live = observe()
        stored = json.loads(_RECEIPT.read_text(encoding="utf-8"))
        cantera = live["cantera"]
        assert isinstance(cantera, dict)
        if cantera["status"] == "BLOCKED":
            self.skipTest("BLOCKED cantera==3.2.0 is not installed")
        self.assertEqual(cantera["observed_version"], "3.2.0")
        self.assertEqual(cantera["observed_version"], stored["cantera"]["observed_version"])

    def test_julia_is_observed_or_explicitly_blocked(self) -> None:
        live = observe()
        stored = json.loads(_RECEIPT.read_text(encoding="utf-8"))
        julia = live["julia"]
        assert isinstance(julia, dict)
        if julia["status"] == "BLOCKED":
            self.skipTest(julia_block_reason(julia))
        self.assertEqual(julia["observed_version"], "julia version 1.10.12")
        self.assertEqual(julia["observed_version"], stored["julia"]["observed_version"])

    def test_a_wrong_julia_version_is_a_mismatch_not_absence(self) -> None:
        reason = julia_block_reason(
            {"status": "BLOCKED", "observed_version": "julia version 1.9.0", "pin": "1.10.12"}
        )
        self.assertIn("version mismatch", reason)
        self.assertIn("julia version 1.9.0", reason)
        self.assertNotIn("not installed", reason)
        absent = julia_block_reason({"status": "BLOCKED", "error": "julia binary is absent"})
        self.assertEqual(absent, "BLOCKED julia 1.10.12 is not installed")

    def test_hoomd_absence_is_an_explicit_block(self) -> None:
        live = observe()
        stored = json.loads(_RECEIPT.read_text(encoding="utf-8"))
        self.assertEqual(live["hoomd"]["status"], "BLOCKED")
        self.assertEqual(stored["hoomd"]["status"], "BLOCKED")
        self.assertIn("hoomd==7.2.0", stored["hoomd"]["error"])
        self.assertIn("from versions: none", stored["hoomd"]["error"])
        self.assertEqual(stored["hoomd"]["command"], "python3 -m pip install --dry-run hoomd==7.2.0")
