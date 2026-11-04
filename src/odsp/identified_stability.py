# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Identified stability is not executed without its native checkout."""

from odsp.scientific_state import RCI_CLONE_ERROR


def execute(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError("identified stability execution blocked: " + RCI_CLONE_ERROR)
