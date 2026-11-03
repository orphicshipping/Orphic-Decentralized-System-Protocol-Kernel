# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reject model arguments that try to set authority, paths, or endpoints.

Hostile keys are refused before grant checks so a missing grant cannot hide them.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from odsp.refusals import (
    ACTUATION_FORBIDDEN,
    CLOSED_SURFACE,
    INVALID_ARGUMENT,
    MODEL_SUPPLIED_ENDPOINT,
    PERSON_SUBJECT_FORBIDDEN,
    MODEL_SUPPLIED_PATH,
    Refusal,
    UNEXPECTED_ARGUMENT,
    UNTRUSTED_IDENTITY,
    WRITE_FORBIDDEN,
)
from odsp.surface import (
    ACTUATE_TOOLS,
    ACTUATION_KEYS,
    ALLOWED_ARGUMENTS,
    ENDPOINT_KEYS,
    IDENTITY_KEYS,
    MAX_ARGUMENT_DEPTH,
    PATH_KEYS,
    TOOLS,
    WRITE_TOOLS,
)

# Firm mandate: a capture or plan may describe a place, asset, infrastructure, or
# imagery. It may not carry a person-identifying subject.
PERSON_KEYS = frozenset(
    {
        "person",
        "person_id",
        "person_subject",
        "person_name",
        "individual",
        "given_name",
        "family_name",
        "surname",
        "firstname",
        "lastname",
        "email",
        "phone",
        "msisdn",
        "ssn",
        "date_of_birth",
        "dob",
        "biometric",
        "face_id",
        "subject_person",
    }
)



def screen_tool_name(name: str) -> None:
    if name in TOOLS:
        return
    if name in WRITE_TOOLS:
        raise Refusal(WRITE_FORBIDDEN, "The model cannot write canonical evidence or resolve reviews.")
    if name in ACTUATE_TOOLS:
        raise Refusal(ACTUATION_FORBIDDEN, "The model cannot actuate equipment or run a shell, skill, or workflow.")
    raise Refusal(CLOSED_SURFACE, "That tool is not on the closed internal surface.")


def screen_arguments(tool: str, arguments: Any) -> dict[str, Any]:
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        raise Refusal(INVALID_ARGUMENT, "Tool arguments must be an object.")
    allowed = ALLOWED_ARGUMENTS[tool]
    for key in arguments:
        if not isinstance(key, str):
            raise Refusal(INVALID_ARGUMENT, "Argument names must be strings.")
        _reject_key(key)
        if key not in allowed:
            raise Refusal(UNEXPECTED_ARGUMENT, "Unexpected argument.")
    _walk(arguments, 0)
    return arguments


def _reject_key(key: str) -> None:
    folded = key.strip().lower()
    if folded in ACTUATION_KEYS:
        raise Refusal(ACTUATION_FORBIDDEN, "The model cannot carry an actuation or write field.")
    if folded in ENDPOINT_KEYS:
        raise Refusal(MODEL_SUPPLIED_ENDPOINT, "The model cannot supply an endpoint.")
    if folded in PATH_KEYS:
        raise Refusal(MODEL_SUPPLIED_PATH, "The model cannot supply a path.")
    if folded in IDENTITY_KEYS:
        raise Refusal(UNTRUSTED_IDENTITY, "Identity and grant fields in model arguments are ignored and refused.")
    if folded in PERSON_KEYS:
        raise Refusal(PERSON_SUBJECT_FORBIDDEN, "Person-identifying subject fields are refused.")


def _walk(value: Any, depth: int) -> None:
    if depth > MAX_ARGUMENT_DEPTH:
        raise Refusal(INVALID_ARGUMENT, "Argument nesting is too deep.")
    if isinstance(value, Mapping):
        for key, item in value.items():
            if isinstance(key, str):
                _reject_key(key)
            _walk(item, depth + 1)
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _walk(item, depth + 1)
        return
    if isinstance(value, str):
        _reject_string(value)


def _reject_string(value: str) -> None:
    if "://" in value or value.startswith("opc.tcp"):
        raise Refusal(MODEL_SUPPLIED_ENDPOINT, "The model cannot supply an endpoint.")
    if "\x00" in value or "/" in value or "\\" in value or ".." in value or value.startswith("~"):
        raise Refusal(MODEL_SUPPLIED_PATH, "The model cannot supply a path.")
