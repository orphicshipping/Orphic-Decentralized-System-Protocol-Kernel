# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import random

from odsp.canonical import digest_of
from odsp.coordinator.service import _digest
from odsp.order_properties import declared_order
from odsp.stages import prepare_stage
from tests.support import OdspTest

_SEED = 20261104
_GRANTS = frozenset({"operator.decision"})


def _shuffle_keys(mapping: dict, rng: random.Random) -> dict:
    keys = list(mapping)
    rng.shuffle(keys)
    return {key: mapping[key] for key in keys}


class OrderPropertyTest(OdspTest):
    def test_shuffled_keys_keep_an_order_independent_digest(self) -> None:
        base = {"b": 1, "a": {"z": 2, "y": [3, 1]}, "c": "place"}
        rng = random.Random(_SEED)
        first = digest_of(base)
        request = _digest({"operation": "measure", "arguments": base})
        measured = "independent"
        for _ in range(8):
            shuffled = _shuffle_keys(base, rng)
            if digest_of(shuffled) != first:
                measured = "sensitive"
            arguments = _shuffle_keys(base, rng)
            if _digest({"operation": "measure", "arguments": arguments}) != request:
                measured = "sensitive"
        self.assertEqual(declared_order("canonical_object"), measured)
        self.assertEqual(declared_order("coordinator_request_digest"), measured)

    def test_citation_order_changes_the_decision_identity(self) -> None:
        left = "sha256:" + "ab" * 32
        right = "sha256:" + "cd" * 32
        body = {"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"}
        forward = prepare_stage(
            "decision",
            "place-1",
            body,
            actor="operator.local",
            grants=_GRANTS,
            cited_results=[left, right],
            cited_verifications=[right],
        )
        backward = prepare_stage(
            "decision",
            "place-1",
            body,
            actor="operator.local",
            grants=_GRANTS,
            cited_results=[right, left],
            cited_verifications=[right],
        )
        measured = "sensitive" if forward["identity"] != backward["identity"] else "independent"
        self.assertEqual(declared_order("stage_citation_order"), measured)
