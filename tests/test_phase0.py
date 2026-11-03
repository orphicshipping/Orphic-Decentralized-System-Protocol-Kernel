# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import hashlib
import json
import unittest

from tests.support import REPO


class Phase0DocumentTest(unittest.TestCase):
    def test_pilot_sha_is_the_verified_mirror(self) -> None:
        text = (REPO / "docs" / "PHASE0_REFERENCE_FREEZE.md").read_text(encoding="utf-8")
        sha = "34361b982537e1d9b9cbf7aad5ed9b99cff3887f"
        self.assertIn(f"Pilot commit SHA: {sha}", text)
        self.assertIn("verified mirror", text)
        self.assertIn("not a clone", text)
        self.assertIn("https://github.com/orphicsystems/Orphic-Decentralized-Systems-Protocol", text)
        self.assertIn("odsp-pilot-extract", text)
        self.assertIn("owner", text.lower())
        pins = json.loads((REPO / "src" / "odsp" / "pins.json").read_text(encoding="utf-8"))
        self.assertEqual(pins["pilot_commit"], sha)
        self.assertEqual(pins["origin"], "internal")
        source = REPO / "src" / "odsp" / "instruments" / "covariance.py"
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        self.assertEqual(pins["instruments"][0]["source_sha256"], digest)

    def test_sources_carry_the_agpl_notice(self) -> None:
        license_text = (REPO / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("GNU AFFERO GENERAL PUBLIC LICENSE", license_text)
        for path in (REPO / "src" / "odsp").rglob("*.py"):
            head = path.read_text(encoding="utf-8").splitlines()[:2]
            self.assertIn("SPDX-License-Identifier: AGPL-3.0-or-later", "\n".join(head), path)
