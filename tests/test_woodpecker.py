# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import re
from pathlib import Path

from tests.support import OdspTest

ROOT = Path(__file__).resolve().parents[1]
CI = ROOT / ".github/workflows/ci.yml"
WP = ROOT / ".woodpecker.yml"
DOC = ROOT / "docs/WOODPECKER.md"


def _run_lines(text: str) -> list[str]:
    return [line.split("run:", 1)[1].strip() for line in text.splitlines() if line.strip().startswith("run:")]


class WoodpeckerCiTest(OdspTest):
    def test_woodpecker_runs_the_same_unit_commands_and_pins(self) -> None:
        ci = CI.read_text(encoding="utf-8")
        wp = WP.read_text(encoding="utf-8")
        runs = _run_lines(ci)
        unit = (
            "python -m pip install -r requirements-test.txt",
            'python -m pip install --target "$HOME/.odsp-pin" "pyproj==3.7.2"',
            'ODSP_PYPROJ_PREFIX="$HOME/.odsp-pin" PYTHONPATH=src python -W error::ResourceWarning -m unittest discover -s tests -t .',
        )
        for command in unit:
            self.assertIn(command, runs)
            self.assertEqual(wp.count(command), 1)
        cantera = 'python -m pip install "cantera==3.2.0"'
        self.assertEqual(runs.count(cantera), 1)
        self.assertEqual(wp.count(cantera), 1)
        wheel = "rm -rf /tmp/odsp-dist /tmp/odsp-wheel && python -m pip wheel . -w /tmp/odsp-dist --no-deps && python -m venv /tmp/odsp-wheel && /tmp/odsp-wheel/bin/pip install --no-deps /tmp/odsp-dist/*.whl && env -u PYTHONPATH /tmp/odsp-wheel/bin/python scripts/wheel_smoke.py"
        self.assertEqual(runs.count(wheel), 1)
        self.assertEqual(wp.count(wheel), 1)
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
        self.assertIn(coordinator, runs)
        self.assertNotIn("tests.test_coordinator", wp)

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
