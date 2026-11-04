# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Identified stability is not executed without its native checkout."""

from odsp.rci_calibration import MIRROR_LIMIT


def execute(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError(MIRROR_LIMIT)
