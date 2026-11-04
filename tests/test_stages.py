# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.policy import load_policy
from odsp.refusals import DECISION_FORBIDDEN, STAGE_FORBIDDEN
from tests.support import OdspTest

_OPERATOR = frozenset({"operator.decision", "stage.evidence", "stage.result", "stage.verification"})
_COMPUTATION = {"schema": "odsp.computation_result.v1", "record_type": "result", "value": 1}
_EVIDENCE = {"schema": "odsp.geographic_capture.v1", "record_type": "evidence", "capture_type": "geo.metrology"}


class StageChainTest(OdspTest):
    def test_computation_cannot_become_evidence_or_admitted_state_and_decision_is_operator_only(self) -> None:
        world = self.world(grants=["capabilities.list"])
        store = world.store
        disguised = {"schema": "odsp.computation_result.v1", "record_type": "evidence", "value": 1}
        with self.assertRaises(Exception) as caught:
            store.retain_stage("evidence", "entity-1", disguised, actor="operator.local", grants=_OPERATOR)
        self.assertEqual(getattr(caught.exception, "code", None), STAGE_FORBIDDEN)
        self.assertEqual(caught.exception.message, "A computation result cannot be retained as evidence or admitted state.")
        for stage in ("evidence", "admitted_state"):
            with self.assertRaises(Exception) as caught:
                store.retain_stage(stage, "entity-1", _COMPUTATION, actor="operator.local", grants=_OPERATOR)
            self.assertEqual(getattr(caught.exception, "code", None), STAGE_FORBIDDEN)
        with self.assertRaises(Exception) as caught:
            store.retain_stage(
                "decision",
                "entity-1",
                {"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"},
                actor="operator.local",
                grants=_OPERATOR,
                cited_results=["sha256:" + "ab" * 32],
                cited_verifications=["sha256:" + "cd" * 32],
            )
        self.assertEqual(getattr(caught.exception, "code", None), DECISION_FORBIDDEN)
        evidence = store.retain_stage("evidence", "entity-1", _EVIDENCE, actor="operator.local", grants=_OPERATOR)
        result = store.retain_stage("result", "entity-1", _COMPUTATION, actor="operator.local", grants=_OPERATOR)
        verification = store.retain_stage(
            "verification",
            "entity-1",
            {"schema": "odsp.verification.v1", "record_type": "verification", "outcome": "held"},
            actor="operator.local",
            grants=_OPERATOR,
        )
        operator = self.world(
            "operator.duty",
            grants=["operator.decision", "stage.evidence", "stage.result", "stage.verification"],
            store=store,
            root=world.root,
        )
        policy = load_policy(operator.policy_path)
        decision = store.retain_stage(
            "decision",
            "entity-1",
            {"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"},
            actor=policy.principal_id,
            grants=set(),
            policy=policy,
            cited_results=[result["identity"]],
            cited_verifications=[verification["identity"]],
        )
        self.assertNotEqual(evidence["identity"], result["identity"])
        self.assertEqual(decision["grant"], "operator.decision")
        events = [event for event in store.audit_events() if event["kind"] == "stage"]
        self.assertGreaterEqual(len(events), 4)
        self.assertTrue(all(event["tool"] for event in events))
