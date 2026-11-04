# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Identified-design execution stays blocked. Semantic binding is identified_semantics."""

from odsp.identified_semantics import SCOPE
from odsp.scientific_state import RCI_CLONE_ERROR

__all__ = ["SCOPE", "execute"]


def execute(*_args: object, **_kwargs: object) -> None:
    raise RuntimeError("identified design execution blocked: " + RCI_CLONE_ERROR)
