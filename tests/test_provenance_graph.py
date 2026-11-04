# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.provenance_graph import affected, graph_from_records
from odsp.refusals import Refusal
from tests.support import OdspTest


def _digest(label: str) -> str:
    return "sha256:" + (label.encode().hex() + "ab" * 32)[:64]


def _node(label: str, kind: str, inputs: list[str]) -> dict:
    return {"identity": _digest(label), "kind": kind, "inputs": inputs}


class ProvenanceGraphTest(OdspTest):
    def test_a_changed_source_affects_the_diamond_and_not_the_other_branch(self) -> None:
        source = _digest("obs")
        other = _digest("other")
        result_a = _digest("ra")
        result_b = _digest("rb")
        decision = _digest("d")
        unrelated = _digest("ru")
        records = [
            _node("obs", "observation", []),
            _node("t1", "transform", [source]),
            _node("t2", "transform", [source]),
            _node("i1", "instrument", [_digest("t1")]),
            _node("i2", "instrument", [_digest("t2")]),
            _node("ra", "result", [_digest("i1")]),
            _node("rb", "result", [_digest("i2")]),
            _node("d", "decision", [result_a, result_b]),
            _node("other", "observation", []),
            _node("ru", "result", [other]),
        ]
        graph = graph_from_records(records)
        hit = affected(graph, source)
        self.assertEqual(hit, frozenset({result_a, result_b, decision}))
        self.assertNotIn(unrelated, hit)

    def test_a_cycle_is_refused(self) -> None:
        left = _digest("a")
        right = _digest("b")
        records = [
            {"identity": left, "kind": "result", "inputs": [right]},
            {"identity": right, "kind": "result", "inputs": [left]},
        ]
        with self.assertRaises(Refusal) as caught:
            graph_from_records(records)
        self.assertEqual(caught.exception.message, "Provenance records contain a cycle.")

    def test_a_chain_about_3000_deep_is_a_refusal_when_it_cycles(self) -> None:
        count = 3000
        identities = [_digest(f"n{index}") for index in range(count)]
        self.assertEqual(len(set(identities)), count)
        cycle = [
            {"identity": identities[index], "kind": "result", "inputs": [identities[(index + 1) % count]]}
            for index in range(count)
        ]
        with self.assertRaises(Refusal) as caught:
            graph_from_records(cycle)
        self.assertEqual(caught.exception.message, "Provenance records contain a cycle.")
        chain = [{"identity": identities[0], "kind": "observation", "inputs": []}]
        chain.extend(
            {"identity": identities[index], "kind": "result", "inputs": [identities[index - 1]]}
            for index in range(1, count)
        )
        self.assertEqual(len(graph_from_records(chain)), count)
