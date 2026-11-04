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

    def bubblewrap_argv(self, command: list[str], cwd: str) -> list[str]:
        """Build an optional bwrap command line. This does not execute it.

        The instrument sandbox stays the pivot_root companion. Bubblewrap is a
        second, opt-in launcher and is fail-closed when the binary is absent.
        """
        if self.mode != "bubblewrap":
            raise ValueError("bubblewrap argv is only built for bubblewrap mode")
        if not command or any("\0" in part for part in command):
            raise ValueError("invalid bubblewrap command")
        return [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--clearenv",
            "--bind",
            cwd,
            cwd,
            "--chdir",
            cwd,
            "--",
            *command,
        ]

    def resolve(self) -> dict[str, str]:
        if self.mode == "limits":
            return {"mode": "limits", "sandbox": "pivot_root", "bubblewrap": "not_selected", "executes_sandbox": "pivot_root"}
        if shutil.which("bwrap") is None:
            raise ProcessPolicyHeld("bubblewrap_missing")
        return {
            "mode": "bubblewrap",
            "sandbox": "pivot_root",
            "bubblewrap": "available",
            "executes_sandbox": "pivot_root",
        }
