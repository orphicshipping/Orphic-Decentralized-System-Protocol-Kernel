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


def _ci_jobs(text: str) -> dict[str, list[str]]:
    """Commands for each GitHub Actions job. A prefix stays part of that job's command."""
    jobs: dict[str, list[str]] = {}
    current: str | None = None
    in_jobs = False
    for line in text.splitlines():
        if line.startswith("jobs:"):
            in_jobs = True
            continue
        if not in_jobs:
            continue
        if line.startswith("  ") and not line.startswith("   ") and line.rstrip().endswith(":"):
            current = line.strip()[:-1]
            jobs.setdefault(current, [])
            continue
        stripped = line.strip()
        if current is not None and stripped.startswith("run:"):
            jobs[current].append(stripped.split("run:", 1)[1].strip())
    return jobs


def _woodpecker_steps(text: str) -> dict[str, list[str]]:
    """Commands for each Woodpecker step. A prefix stays part of that step's command."""
    steps: dict[str, list[str]] = {}
    current: str | None = None
    in_commands = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("- name:"):
            current = stripped.split(":", 1)[1].strip()
            steps.setdefault(current, [])
            in_commands = False
            continue
        if current is None:
            continue
        if stripped == "commands:":
            in_commands = True
            continue
        if in_commands and stripped.startswith("- "):
            steps[current].append(stripped[2:].strip())
            continue
        if in_commands and stripped and not line.startswith((" ", "\t")):
            in_commands = False
    return steps


def _has_command(commands: list[str], expected: str) -> bool:
    return expected in commands


class WoodpeckerCiTest(OdspTest):
    def test_woodpecker_runs_the_same_unit_commands_and_pins(self) -> None:
        ci = CI.read_text(encoding="utf-8")
        wp = WP.read_text(encoding="utf-8")
        jobs = _ci_jobs(ci)
        steps = _woodpecker_steps(wp)
        runs = jobs["unit"]
        woodpecker = steps["unit"]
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
        self.assertTrue(_has_command(jobs["coordinator"], coordinator))
        self.assertFalse(_has_command(runs, coordinator))
        self.assertFalse(any("tests.test_coordinator" in command for command in woodpecker))

    def test_a_prefixed_step_is_not_the_required_command(self) -> None:
        required = 'ODSP_PYPROJ_PREFIX="$HOME/.odsp-pin" PYTHONPATH=src python -W error::ResourceWarning -m unittest discover -s tests -t .'
        prefixed = f"true || {required}"
        ci = (
            "jobs:\n"
            "  unit:\n"
            "    steps:\n"
            f"      - name: unit\n        run: {prefixed}\n"
            "  coordinator:\n"
            "    steps:\n"
            f"      - name: coordinator\n        run: {required}\n"
        )
        jobs = _ci_jobs(ci)
        self.assertFalse(_has_command(jobs["unit"], required))
        self.assertTrue(_has_command(jobs["coordinator"], required))
        woodpecker = (
            "steps:\n"
            "  - name: unit\n"
            "    commands:\n"
            f"      - {prefixed}\n"
            "  - name: other\n"
            "    commands:\n"
            f"      - {required}\n"
        )
        steps = _woodpecker_steps(woodpecker)
        self.assertFalse(_has_command(steps["unit"], required))
        self.assertTrue(_has_command(steps["other"], required))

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
