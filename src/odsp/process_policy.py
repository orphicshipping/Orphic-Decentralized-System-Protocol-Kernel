# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Optional process policy. The default sandbox remains pivot_root.

Adapted from the pilot src/ciw/process_policy.py. `limits` records rlimits.
`bubblewrap` is optional and fail-closed when `bwrap` is absent. This module
does not replace the companion namespace.
"""

from __future__ import annotations

import math
import shutil
from dataclasses import dataclass


class ProcessPolicyHeld(Exception):
    def __init__(self, reason: str = "sandbox_backend_unavailable") -> None:
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class ProcessPolicy:
    mode: str = "limits"
    wall_seconds: float = 30.0
    cpu_seconds: int = 5
    memory_bytes: int = 512 * 1024 * 1024
    file_bytes: int = 16 * 1024 * 1024
    max_processes: int = 16

    def __post_init__(self) -> None:
        if self.mode not in {"limits", "bubblewrap"}:
            raise ValueError("unknown process policy mode")
        if type(self.wall_seconds) not in (int, float) or not math.isfinite(self.wall_seconds) or not 0 < self.wall_seconds <= 300:
            raise ValueError("invalid process wall limit")
        if not 1 <= self.cpu_seconds <= 300:
            raise ValueError("invalid cpu limit")

    def resolve(self) -> dict[str, str]:
        if self.mode == "limits":
            return {"mode": "limits", "sandbox": "pivot_root", "bubblewrap": "not_selected"}
        if shutil.which("bwrap") is None:
            raise ProcessPolicyHeld("bubblewrap_missing")
        return {"mode": "bubblewrap", "sandbox": "pivot_root", "bubblewrap": "available"}
