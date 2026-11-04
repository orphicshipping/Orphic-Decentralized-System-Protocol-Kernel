# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read the pilot release ledger. Reading a row does not qualify or execute it.

Extracted from src/ciw/services.py ledger_read and src/ciw/capability-ledger.json
at odsp-pilot-extract 34361b98.
"""

from __future__ import annotations

import json
from importlib.resources import files
from typing import Any


class LedgerRefusal(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def load_ledger() -> dict[str, Any]:
    return json.loads(files("odsp").joinpath("capability_ledger.json").read_text(encoding="utf-8"))


def ledger_read(capability_id: str) -> dict[str, Any]:
    rows = load_ledger()["capabilities"]
    for item in rows:
        if item["id"] == capability_id:
            return {
                "record": item,
                "authorizes_execution": False,
                "note": "Release-ledger row. Reading it does not execute or qualify the capability.",
            }
    raise LedgerRefusal("unknown_ledger_id")
