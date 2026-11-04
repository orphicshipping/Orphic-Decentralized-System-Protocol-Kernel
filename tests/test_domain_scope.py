# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import subprocess
import sys

from odsp.refusals import DOMAIN_FORBIDDEN, NOT_A_RESULT
from tests.support import CAPTURE, REPO, OdspTest


class DomainScopeTest(OdspTest):
    def test_finance_and_trade_are_not_retained(self) -> None:
        world = self.world("operator.retain", grants=["operator.retain"])
        for capture_type in ("finance.tick", "trade.order"):
            with self.assertRaises(Exception) as caught:
                world.store.retain_observation(
                    {"capture_type": capture_type, "domain": capture_type.split(".", 1)[0]},
                    operator_id="operator.local",
                )
            self.assertEqual(getattr(caught.exception, "code", None), DOMAIN_FORBIDDEN)
        payload = world.root / "finance.json"
        payload.write_text(json.dumps({"capture_type": "finance.tick", "domain": "finance"}), encoding="utf-8")
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "odsp.operator",
                "retain",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
                "--payload",
                str(payload),
            ],
            check=False,
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO / "src")},
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("domain", result.stderr)

    def test_compare_rejects_a_capture(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        self.assert_refusal(
            world.facade,
            "compare",
            {"left_id": evidence_id, "right_id": evidence_id},
            NOT_A_RESULT,
        )
