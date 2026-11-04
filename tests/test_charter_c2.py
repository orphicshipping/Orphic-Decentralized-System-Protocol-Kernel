# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.capability_ledger import LedgerRefusal, ledger_read
from tests.support import OdspTest


class CharterLedgerTest(OdspTest):
    def test_reading_the_ledger_does_not_qualify_or_execute(self) -> None:
        row = ledger_read("public_core")
        self.assertFalse(row["authorizes_execution"])
        self.assertEqual(row["record"]["qualified"], "not_assessed")
        self.assertIn("does not execute or qualify", row["note"])
        with self.assertRaises(LedgerRefusal) as caught:
            ledger_read("not-a-capability")
        self.assertEqual(caught.exception.code, "unknown_ledger_id")
