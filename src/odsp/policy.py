# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Launch policy. Loaded by the operator process. Never accepted from a model call."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from odsp.pins import pin_index
from odsp.surface import ADMIT_GRANT, KNOWN_GRANTS

_ID = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")


class PolicyError(Exception):
    pass


@dataclass(frozen=True)
class Policy:
    principal_id: str
    operator_id: str
    grants: frozenset[str]
    instruments: frozenset[str]
    compare_summary: str

    def has(self, grant: str) -> bool:
        return grant in self.grants


def load_policy(path: Path) -> Policy:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PolicyError("Launch policy is not readable JSON.") from exc
    if not isinstance(raw, dict):
        raise PolicyError("Launch policy must be an object.")
    if raw.get("schema") != "odsp.launch_policy.v1":
        raise PolicyError("Launch policy schema is not odsp.launch_policy.v1.")
    principal_id = _ident(raw.get("principal_id"), "principal_id")
    operator_id = _ident(raw.get("operator_id"), "operator_id")
    grants = _grant_set(raw.get("grants"))
    instruments = _instrument_set(raw.get("instruments"))
    compare = raw.get("compare")
    if not isinstance(compare, dict) or compare.get("summary") != "covariance_trace":
        raise PolicyError("Launch policy compare summary must be covariance_trace.")
    extra = set(raw) - {"schema", "principal_id", "operator_id", "grants", "instruments", "compare"}
    if extra:
        raise PolicyError("Launch policy contains unsupported fields.")
    return Policy(
        principal_id=principal_id,
        operator_id=operator_id,
        grants=grants,
        instruments=instruments,
        compare_summary="covariance_trace",
    )


def _ident(value: object, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise PolicyError(f"{field} is not a host identifier.")
    return value


def _grant_set(value: object) -> frozenset[str]:
    if not isinstance(value, list) or not value or not all(isinstance(item, str) for item in value):
        raise PolicyError("grants must be a non-empty list of known grants.")
    unknown = [item for item in value if item not in KNOWN_GRANTS]
    if unknown:
        raise PolicyError("Launch policy grants a capability that is not on the closed surface.")
    grants = frozenset(value)
    if ADMIT_GRANT in grants and grants != frozenset({ADMIT_GRANT}):
        raise PolicyError("plan.admit cannot be combined with plan.create or any other model grant.")
    return grants


def _instrument_set(value: object) -> frozenset[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise PolicyError("instruments must be a list of pinned instrument ids.")
    known = pin_index()
    unknown = [item for item in value if item not in known]
    if unknown:
        raise PolicyError("Launch policy names an instrument that is not pinned.")
    return frozenset(value)
