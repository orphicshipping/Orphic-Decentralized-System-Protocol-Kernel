# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from tests.support import OdspTest

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github/workflows/ci.yml"
WP = ROOT / ".woodpecker.yml"
DOC = ROOT / "docs/WOODPECKER.md"


def _ci_commands(text: str) -> list[str]:
    """Values of GitHub Actions `run:` keys. A prefix is part of the command."""
    commands = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("run:"):
            commands.append(stripped.split("run:", 1)[1].strip())
    return commands


def _woodpecker_commands(text: str) -> list[str]:
    """Items under a Woodpecker `commands:` list. A prefix is part of the command."""
    commands: list[str] = []
    in_commands = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped == "commands:":
            in_commands = True
            continue
        if not in_commands:
            continue
        if stripped.startswith("- "):
            commands.append(stripped[2:].strip())
            continue
        if stripped and not line.startswith((" ", "\t")):
            in_commands = False
    return commands


def _has_command(commands: list[str], expected: str) -> bool:
    return expected in commands


class WoodpeckerCiTest(OdspTest):
    def test_woodpecker_runs_the_same_unit_commands_and_pins(self) -> None:
        ci = CI.read_text(encoding="utf-8")
        wp = WP.read_text(encoding="utf-8")
        runs = _ci_commands(ci)
        woodpecker = _woodpecker_commands(wp)
        unit = (
            "python -m pip install -r requirements-test.txt",
            'python -m pip install --target "$HOME/.odsp-pin" "pyproj==3.7.2"',
            'ODSP_PYPROJ_PREFIX="$HOME/.odsp-pin" PYTHONPATH=src python -W error::ResourceWarning -m unittest discover -s tests -t .',
        )
        for command in unit:
            self.assertTrue(_has_command(runs, command))
            self.assertEqual(woodpecker.count(command), 1)
        cantera = 'python -m pip install "cantera==3.2.0"'
        self.assertEqual(runs.count(cantera), 1)
        self.assertEqual(woodpecker.count(cantera), 1)
        wheel = "rm -rf /tmp/odsp-dist /tmp/odsp-wheel && python -m pip wheel . -w /tmp/odsp-dist --no-deps && python -m venv /tmp/odsp-wheel && /tmp/odsp-wheel/bin/pip install --no-deps /tmp/odsp-dist/*.whl && env -u PYTHONPATH /tmp/odsp-wheel/bin/python scripts/wheel_smoke.py"
        self.assertEqual(runs.count(wheel), 1)
        self.assertEqual(woodpecker.count(wheel), 1)
        self.assertIn("cantera==3.2.0", (ROOT / "requirements-test.txt").read_text(encoding="utf-8"))
        self.assertIn('python-version: ["3.12", "3.13"]', ci)
        self.assertIn("python:3.12.12-bookworm@sha256:", wp)
        self.assertIn("python:3.13.9-bookworm@sha256:", wp)
        self.assertIn("event: push", wp)
        self.assertIn("event: pull_request", wp)
        self.assertEqual(wp.count("branch: main"), 2)
        self.assertIsNone(re.search(r"ODSP_POSTGRES_DSN\s*[:=]", wp))
        self.assertNotIn("from_secret", wp)
        self.assertIn("ODSP_POSTGRES_DSN:", ci)
        coordinator = "PYTHONPATH=src python -W error::ResourceWarning -m unittest tests.test_coordinator -q"
        self.assertTrue(_has_command(runs, coordinator))
        self.assertFalse(any("tests.test_coordinator" in command for command in woodpecker))

    def test_a_prefixed_step_is_not_the_required_command(self) -> None:
        required = 'ODSP_PYPROJ_PREFIX="$HOME/.odsp-pin" PYTHONPATH=src python -W error::ResourceWarning -m unittest discover -s tests -t .'
        prefixed = f"true || {required}"
        self.assertFalse(_has_command(_ci_commands(f"run: {prefixed}\n"), required))
        self.assertFalse(_has_command(_woodpecker_commands(f"commands:\n  - {prefixed}\n"), required))
        self.assertTrue(_has_command(_ci_commands(f"run: {required}\n"), required))
        self.assertTrue(_has_command(_woodpecker_commands(f"commands:\n  - {required}\n"), required))

    def test_wheel_smoke_imports_the_coordinator_and_the_service(self) -> None:
        source = (ROOT / "scripts" / "wheel_smoke.py").read_text(encoding="utf-8")
        self.assertIn("import odsp.coordinator\n", source)
        self.assertIn("from odsp.coordinator.service import Coordinator\n", source)
        env = os.environ.copy()
        env["PYTHONPATH"] = str(ROOT / "src")
        env.pop("ODSP_PYPROJ_PREFIX", None)
        completed = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "wheel_smoke.py")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("odsp wheel smoke ok", completed.stdout)

    def test_woodpecker_doc_covers_owner_setup(self) -> None:
        doc = DOC.read_text(encoding="utf-8")
        for phrase in (
            "WOODPECKER_GITHUB_CLIENT",
            "WOODPECKER_GITHUB_SECRET",
            "/authorize",
            "Trusted",
            "awaiting approval",
            "ODSP_POSTGRES_DSN",
            "pyproj==3.7.2",
            "PROJ 9.5.1",
            "woodpecker-cli lint .woodpecker.yml",
        ):
            self.assertIn(phrase, doc)
