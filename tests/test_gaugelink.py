# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from odsp.gaugelink import LIVE_BLOCKED, replay_journal, same_contract, simulate
from tests.support import OdspTest

_CAL = "sha256:" + "ab" * 32


class GaugeLinkTest(OdspTest):
    def test_journal_and_simulator_share_the_contract_and_live_is_blocked(self) -> None:
        journal = {
            "schema": "odsp.gaugelink-journal.v1",
            "samples": [
                {
                    "device_id": "gauge-7",
                    "calibration_ref": _CAL,
                    "unit": "K",
                    "clock": "2026-10-01T00:00:00Z",
                    "uncertainty": 0.1,
                    "value": 300.0,
                }
            ],
        }
        replayed = replay_journal(json.dumps(journal).encode())
        simulated = simulate("gauge-7", _CAL, "K", "2026-10-01T00:00:00Z", 0.1, seed=7)
        again = simulate("gauge-7", _CAL, "K", "2026-10-01T00:00:00Z", 0.1, seed=7)
        self.assertEqual(simulated["value"], again["value"])
        self.assertTrue(same_contract(replayed[0], simulated))
        self.assertEqual(replayed[0]["actuation"], "not_permitted")
        self.assertIn("OPC UA", LIVE_BLOCKED)
        self.assertIn("authorized device", simulated["live"])
        refused = replay_journal(b'{"schema":"odsp.gaugelink-journal.v1","samples":[{"value": NaN}]}')
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["code"], "invalid_argument")
        self.assertFalse(refused["authorizes_execution"])
        self.assertEqual(refused["samples"], [])
