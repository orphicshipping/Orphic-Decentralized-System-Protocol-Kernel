# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Recursive admission of model arguments.

Adapted from the pilot src/ciw/services.py admit(). The pilot checks pin and
identity keys only at the top level. This walk is recursive. The argument
budget is 65536 canonical bytes.
"""

from __future__ import annotations

from typing import Any

from odsp.canonical import canonical_bytes
from odsp.refusals import INVALID_ARGUMENT, MODEL_SUPPLIED_PATH, UNTRUSTED_IDENTITY, Refusal
from odsp.surface import TOOLS

_PIN_FIELDS = frozenset(
    {"checkout", "python", "python_executable", "provider_revision", "pin", "repository", "configuration"}
)
_IDENTITY_FIELDS = frozenset({"owner", "principal", "agent_id"})
_MAX_BYTES = 65536


def _walk(value: Any) -> None:
    if isinstance(value, dict):
        for key, child in value.items():
            if isinstance(key, str):
                folded = key.strip().lower()
                if folded in _PIN_FIELDS:
                    raise Refusal(MODEL_SUPPLIED_PATH, "The model cannot supply a checkout or a pin.")
                if folded in _IDENTITY_FIELDS:
                    raise Refusal(UNTRUSTED_IDENTITY, "Identity fields in model arguments are refused.")
            _walk(child)
    elif isinstance(value, list):
        for child in value:
            _walk(child)


def admit_arguments(name: str, arguments: Any) -> None:
    if name not in TOOLS:
        raise Refusal(INVALID_ARGUMENT, "Unknown service.")
    if not isinstance(arguments, dict):
        raise Refusal(INVALID_ARGUMENT, "Service arguments must be an object.")
    _walk(arguments)
    try:
        size = len(canonical_bytes(arguments))
    except ValueError as exc:
        raise Refusal(INVALID_ARGUMENT, "Request exceeds the argument budget.") from exc
    if size > _MAX_BYTES:
        raise Refusal(INVALID_ARGUMENT, "Request exceeds the argument budget.")
