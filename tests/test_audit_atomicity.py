# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json

from odsp.operator import main
from odsp.policy import load_policy
from odsp.store import JournalError
from tests.support import CAPTURE, INSTRUMENT, OdspTest


class AuditAtomicityTest(OdspTest):
    def _plan(self):
        model = self.world()
        evidence = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        plan = model.facade.call(
            "plan_create",
            {"instrument_id": INSTRUMENT, "evidence_ids": [evidence], "parameters": {"model": "identity"}},
        )
        return model, self.operator_for(model), plan

    def test_a_journal_failure_admits_nothing_and_the_command_fails(self) -> None:
        model, operator, plan = self._plan()
        original = operator.store._append_jsonl

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        journal = model.store.jsonl_path
        journal.chmod(0o444)
        try:
            code = main(
                [
                    "admit",
                    "--policy",
                    str(operator.policy_path),
                    "--evidence-root",
                    str(model.store.root),
                    "--plan-id",
                    plan["plan_id"],
                    "--digest",
                    plan["digest"],
                ]
            )
        finally:
            journal.chmod(0o644)
        self.assertEqual(code, 2)
        self.assertFalse(operator.store.is_admitted(plan["plan_id"]))
        self.assertFalse(any(event["tool"] == "operator.admit" for event in operator.store.audit_events()))
        admitted = operator.facade.admit_plan(plan["plan_id"], plan["digest"])
        self.assertFalse(admitted["replay"])
        again = operator.facade.admit_plan(plan["plan_id"], plan["digest"])
        self.assertTrue(again["replay"])
        self.assertEqual(
            int(operator.store._db.execute("SELECT COUNT(*) FROM admissions").fetchone()[0]),
            1,
        )

    def test_an_admission_write_failure_leaves_no_audit_event(self) -> None:
        model, operator, plan = self._plan()
        operator.store._db.execute(
            "CREATE TRIGGER deny_admit BEFORE INSERT ON admissions BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        before = [event["seq"] for event in operator.store.audit_events()]
        with self.assertRaises(Exception):
            operator.facade.admit_plan(plan["plan_id"], plan["digest"])
        self.assertFalse(operator.store.is_admitted(plan["plan_id"]))
        self.assertEqual([event["seq"] for event in operator.store.audit_events()], before)

    def test_retain_resolve_decide_checkpoint_and_recovery_roll_back_with_the_journal(self) -> None:
        model, operator, _plan = self._plan()
        payload = dict(CAPTURE)
        path = model.root / "capture.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        retain_policy = model.root / "retainer.json"
        # The operator.admit policy cannot retain. A separate principal shares the store.
        from tests.support import write_policy

        retain_policy = write_policy(model.root, "operator.retain", ["operator.retain"])
        original = model.store._append_jsonl

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        journal = model.store.jsonl_path
        journal.chmod(0o444)
        try:
            code = main(
                ["retain", "--policy", str(retain_policy), "--evidence-root", str(model.store.root), "--payload", str(path)]
            )
        finally:
            journal.chmod(0o644)
        self.assertEqual(code, 2)
        self.assertFalse(any(event["tool"] == "operator.retain" for event in model.store.audit_events()))
        subject = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        review = model.facade.call("review_request", {"subject_id": subject, "note": "hold"})
        model.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                operator.facade.resolve_review(review["review_id"], "accepted", "checked")
            self.assertEqual(model.store.get_review(review["review_id"], model.facade.policy.principal_id)["status"], "pending")
            self.assertFalse(any(event["detail"].get("phase") == "before_resolve" for event in model.store.audit_events()))
            archive = model.root / "checkpoint.tar"
            with self.assertRaises(JournalError):
                model.store.write_checkpoint(archive, actor="operator.duty")
            self.assertFalse(archive.exists())
            self.assertFalse(any(event["tool"] == "operator.checkpoint" for event in model.store.audit_events()))
        finally:
            model.store._append_jsonl = original  # type: ignore[method-assign]

        claimed = model.store.claim_run(attempt_key="atom-1", plan_digest=subject, principal_id=model.facade.policy.principal_id)
        self.assertEqual(claimed[0], "execute")
        model.store.hold_for_recovery("atom-1", actor="operator.duty")
        model.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                model.store.release_recovery("atom-1", actor="operator.duty")
            self.assertEqual(model.store.get_run("atom-1")["status"], "recovery_hold")
            with self.assertRaises(JournalError):
                model.store.abandon_recovery("atom-1", actor="operator.duty")
            self.assertEqual(model.store.get_run("atom-1")["status"], "recovery_hold")
        finally:
            model.store._append_jsonl = original  # type: ignore[method-assign]

        policy = load_policy(
            write_policy(
                model.root,
                "operator.decide",
                ["operator.decision", "stage.result", "stage.verification"],
            )
        )
        result = model.store.retain_stage(
            "result",
            "entity-1",
            {"schema": "odsp.computation_result.v1", "record_type": "result", "value": 1},
            actor="operator.decide",
            grants=policy.grants,
        )
        verification = model.store.retain_stage(
            "verification",
            "entity-1",
            {"schema": "odsp.verification.v1", "record_type": "verification", "outcome": "held"},
            actor="operator.decide",
            grants=policy.grants,
        )
        model.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                model.store.retain_stage(
                    "decision",
                    "entity-1",
                    {"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"},
                    actor=policy.principal_id,
                    grants=set(),
                    policy=policy,
                    cited_results=[result["identity"]],
                    cited_verifications=[verification["identity"]],
                )
        finally:
            model.store._append_jsonl = original  # type: ignore[method-assign]
        stages = model.store.list_stages()
        self.assertFalse(any(row["stage"] == "decision" for row in stages))
