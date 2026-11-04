# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from odsp.canonical import canonical_bytes, sha256_digest
from odsp.operator import main
from odsp.policy import load_policy
from odsp.records import validate_observation
from odsp.refusals import RECOVERY_HOLD, Refusal
from odsp.store import JournalError, Store
from tests.support import CAPTURE, INSTRUMENT, OdspTest, write_policy


@contextmanager
def _fail_journal() -> Iterator[None]:
    """Fail every journal append, including stores opened later by operator.main."""
    original = Store._append_jsonl

    def fail(self: Store, _event: dict) -> int:
        raise OSError("disk full")

    Store._append_jsonl = fail  # type: ignore[method-assign]
    try:
        yield
    finally:
        Store._append_jsonl = original  # type: ignore[method-assign]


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
        with _fail_journal():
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

    def _fresh_capture(self, identity: str) -> tuple[dict, str]:
        payload = dict(CAPTURE)
        payload["source_identity"] = identity
        digest = sha256_digest(canonical_bytes(validate_observation(payload)))
        return payload, digest

    def _has_artifact(self, store: Store, digest: str) -> bool:
        row = store._db.execute("SELECT digest FROM artifacts WHERE digest = ?", (digest,)).fetchone()
        return row is not None

    def test_a_fresh_retain_rolls_back_the_insert_and_the_audit(self) -> None:
        """A new observation, not a replay of the plan's capture.

        Commit-then-audit leaves the artifact row. Audit-then-commit leaves the
        operator.retain event when the insert is what fails.
        """
        model, _operator, _plan = self._plan()
        payload, digest = self._fresh_capture("fresh-retain-journal")
        path = model.root / "fresh-capture.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        retain_policy = write_policy(model.root, "operator.retain", ["operator.retain"])
        self.assertNotEqual(digest, sha256_digest(canonical_bytes(validate_observation(dict(CAPTURE)))))
        with _fail_journal():
            code = main(
                ["retain", "--policy", str(retain_policy), "--evidence-root", str(model.store.root), "--payload", str(path)]
            )
        self.assertEqual(code, 2)
        self.assertFalse(self._has_artifact(model.store, digest))
        self.assertFalse(
            any(event["tool"] == "operator.retain" and event["subject_digest"] == digest for event in model.store.audit_events())
        )

        blocked, blocked_digest = self._fresh_capture("fresh-retain-insert")
        model.store._db.execute(
            "CREATE TRIGGER deny_fresh_retain BEFORE INSERT ON artifacts BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                model.store.retain_observation(blocked, operator_id="operator.retain", audit=True)
        finally:
            model.store._db.execute("DROP TRIGGER deny_fresh_retain")
        self.assertFalse(self._has_artifact(model.store, blocked_digest))
        self.assertFalse(
            any(
                event["tool"] == "operator.retain" and event["subject_digest"] == blocked_digest
                for event in model.store.audit_events()
            )
        )

    def test_retain_resolve_decide_checkpoint_and_recovery_roll_back_with_the_journal(self) -> None:
        model, operator, _plan = self._plan()
        subject = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        review = model.facade.call("review_request", {"subject_id": subject, "note": "hold"})

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        original = model.store._append_jsonl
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
        self.assertFalse(
            any(event["kind"] == "stage" and event["detail"].get("stage") == "decision" for event in model.store.audit_events())
        )
        model.store._db.execute(
            "CREATE TRIGGER deny_decision BEFORE INSERT ON stages "
            "WHEN NEW.stage = 'decision' BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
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
            model.store._db.execute("DROP TRIGGER deny_decision")
        self.assertFalse(any(row["stage"] == "decision" for row in model.store.list_stages()))
        self.assertFalse(
            any(event["kind"] == "stage" and event["detail"].get("stage") == "decision" for event in model.store.audit_events())
        )

    def test_plan_create_and_review_request_roll_back_with_the_journal(self) -> None:
        model = self.world()
        evidence = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        arguments = {"instrument_id": INSTRUMENT, "evidence_ids": [evidence], "parameters": {"model": "identity"}}

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        original = model.store._append_jsonl
        model.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal):
                model.facade.call("plan_create", arguments)
        finally:
            model.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(int(model.store._db.execute("SELECT COUNT(*) FROM plans").fetchone()[0]), 0)
        self.assertFalse(any(event["kind"] == "plan" for event in model.store.audit_events()))

        model.store._db.execute("CREATE TRIGGER deny_plan BEFORE INSERT ON plans BEGIN SELECT RAISE(ABORT, 'injected'); END")
        try:
            with self.assertRaises(Refusal):
                model.facade.call("plan_create", arguments)
        finally:
            model.store._db.execute("DROP TRIGGER deny_plan")
        self.assertEqual(int(model.store._db.execute("SELECT COUNT(*) FROM plans").fetchone()[0]), 0)
        self.assertFalse(any(event["kind"] == "plan" for event in model.store.audit_events()))

        created = model.facade.call("plan_create", arguments)
        self.assertEqual(created["status"], "proposed")
        plan_events = [event for event in model.store.audit_events() if event["kind"] == "plan"]
        self.assertEqual(len(plan_events), 1)
        self.assertEqual(plan_events[0]["detail"], {"status": "proposed"})

        model.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal):
                model.facade.call("review_request", {"subject_id": evidence, "note": "hold"})
        finally:
            model.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(int(model.store._db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]), 0)
        self.assertFalse(any(event["kind"] == "review" and event["tool"] == "review_request" for event in model.store.audit_events()))

        model.store._db.execute(
            "CREATE TRIGGER deny_review BEFORE INSERT ON reviews BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Refusal):
                model.facade.call("review_request", {"subject_id": evidence, "note": "hold"})
        finally:
            model.store._db.execute("DROP TRIGGER deny_review")
        self.assertEqual(int(model.store._db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0]), 0)
        self.assertFalse(any(event["kind"] == "review" and event["tool"] == "review_request" for event in model.store.audit_events()))

        review = model.facade.call("review_request", {"subject_id": evidence, "note": "hold"})
        self.assertEqual(review["status"], "pending")
        review_events = [
            event for event in model.store.audit_events() if event["kind"] == "review" and event["tool"] == "review_request"
        ]
        self.assertEqual(len(review_events), 1)
        self.assertEqual(review_events[0]["detail"]["review_id"], review["review_id"])

    def test_release_and_abandon_do_not_audit_a_missed_update(self) -> None:
        model = self.world(grants=["capabilities.list"])
        plan = "sha256:" + "11" * 32
        model.store.claim_run(attempt_key="row-release", plan_digest=plan, principal_id="model.survey")
        model.store.hold_for_recovery("row-release", actor="operator.duty")
        model.store._db.execute(
            "CREATE TRIGGER skip_release BEFORE UPDATE ON runs "
            "WHEN NEW.status = 'claimed' BEGIN SELECT RAISE(IGNORE); END"
        )
        with self.assertRaises(Refusal) as caught:
            model.store.release_recovery("row-release", actor="operator.duty")
        self.assertEqual(caught.exception.code, RECOVERY_HOLD)
        self.assertEqual(model.store.get_run("row-release")["status"], "recovery_hold")
        self.assertFalse(any(event["detail"].get("phase") == "before_release" for event in model.store.audit_events()))

        model.store.claim_run(attempt_key="row-abandon", plan_digest=plan, principal_id="model.survey")
        model.store.hold_for_recovery("row-abandon", actor="operator.duty")
        model.store._db.execute(
            "CREATE TRIGGER skip_abandon BEFORE UPDATE ON runs "
            "WHEN NEW.status = 'failed' BEGIN SELECT RAISE(IGNORE); END"
        )
        with self.assertRaises(Refusal) as abandoned:
            model.store.abandon_recovery("row-abandon", actor="operator.duty")
        self.assertEqual(abandoned.exception.code, RECOVERY_HOLD)
        self.assertEqual(model.store.get_run("row-abandon")["status"], "recovery_hold")
        self.assertFalse(any(event["detail"].get("phase") == "before_abandon" for event in model.store.audit_events()))

    def test_a_failed_checkpoint_audit_keeps_the_previous_archive(self) -> None:
        model = self.world(grants=["operator.checkpoint"])
        archive = model.root / "checkpoint.tar"
        first = model.store.write_checkpoint(archive, actor="operator.duty")
        previous = archive.read_bytes()
        self.assertEqual(sha256_digest(previous), first)
        original = model.store._append_jsonl

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        model.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            model.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertTrue(archive.is_file())
        self.assertEqual(archive.read_bytes(), previous)
        self.assertFalse(archive.with_name(archive.name + ".partial").exists())
        self.assertEqual(
            [event["subject_digest"] for event in model.store.audit_events() if event["tool"] == "operator.checkpoint"],
            [first],
        )
        self.assertTrue(model.store.journal_consistent())
        self.assertFalse(archive.with_name(archive.name + ".previous").exists())

    def test_hold_does_not_audit_a_missed_update(self) -> None:
        model = self.world(grants=["capabilities.list"])
        plan = "sha256:" + "22" * 32
        model.store.claim_run(attempt_key="row-hold", plan_digest=plan, principal_id="model.survey")
        model.store._db.execute(
            "CREATE TRIGGER skip_hold BEFORE UPDATE ON runs "
            "WHEN NEW.status = 'recovery_hold' BEGIN SELECT RAISE(IGNORE); END"
        )
        with self.assertRaises(Refusal) as caught:
            model.store.hold_for_recovery("row-hold", actor="operator.duty")
        self.assertEqual(caught.exception.code, RECOVERY_HOLD)
        self.assertEqual(model.store.get_run("row-hold")["status"], "claimed")
        self.assertFalse(any(event["detail"].get("phase") == "before_hold" for event in model.store.audit_events()))

    def test_checkpoint_failure_at_each_step_leaves_the_previous_archive(self) -> None:
        import tarfile

        model = self.world(grants=["operator.checkpoint"])
        archive = model.root / "checkpoint.tar"
        first = model.store.write_checkpoint(archive, actor="operator.duty")
        previous = archive.read_bytes()
        partial = archive.with_name(archive.name + ".partial")
        backup = archive.with_name(archive.name + ".previous")

        def fail_tar(*_args: object, **_kwargs: object) -> None:
            raise OSError("tar failed")

        original_tar = tarfile.open
        tarfile.open = fail_tar  # type: ignore[assignment]
        try:
            with self.assertRaises(OSError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            tarfile.open = original_tar  # type: ignore[assignment]
        self.assertEqual(archive.read_bytes(), previous)
        self.assertFalse(partial.exists())
        self.assertFalse(backup.exists())

        def fail_append(_event: dict) -> int:
            raise OSError("jsonl failed")

        model.store._append_jsonl = fail_append  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            del model.store._append_jsonl
        self.assertEqual(archive.read_bytes(), previous)
        self.assertFalse(partial.exists())
        self.assertFalse(backup.exists())

        def fail_commit(self: Store) -> None:
            raise OSError("commit failed")

        model.store._commit_audit = fail_commit.__get__(model.store, Store)  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            del model.store._commit_audit
        self.assertEqual(archive.read_bytes(), previous)
        self.assertFalse(partial.exists())
        self.assertFalse(backup.exists())
        self.assertEqual(
            [event["subject_digest"] for event in model.store.audit_events() if event["tool"] == "operator.checkpoint"],
            [first],
        )

        real_replace = os.replace

        def fail_publish(src: object, dst: object) -> None:
            if Path(str(dst)).name.endswith(".tar") and not str(src).endswith(".previous"):
                raise OSError("replace failed")
            real_replace(src, dst)  # type: ignore[arg-type]

        os.replace = fail_publish  # type: ignore[assignment]
        try:
            with self.assertRaises(OSError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            os.replace = real_replace  # type: ignore[assignment]
        self.assertEqual(archive.read_bytes(), previous)
        self.assertFalse(partial.exists())
        self.assertFalse(backup.exists())
        self.assertTrue(model.store.journal_consistent())
        published = [
            event["subject_digest"]
            for event in model.store.audit_events()
            if event["tool"] == "operator.checkpoint"
        ]
        self.assertEqual(published[0], sha256_digest(archive.read_bytes()))
        self.assertGreater(len(published), 1)
        self.assertNotEqual(published[-1], sha256_digest(archive.read_bytes()))

    def test_a_stale_previous_backup_is_not_restored_over_the_archive(self) -> None:
        model = self.world(grants=["operator.checkpoint"])
        archive = model.root / "checkpoint.tar"
        model.store.write_checkpoint(archive, actor="operator.duty")
        current = archive.read_bytes()
        backup = archive.with_name(archive.name + ".previous")
        backup.write_bytes(b"stale-previous")
        real_replace = os.replace

        def fail_aside(src: object, dst: object) -> None:
            if str(dst).endswith(".previous"):
                raise OSError("cannot move the archive aside")
            real_replace(src, dst)  # type: ignore[arg-type]

        os.replace = fail_aside  # type: ignore[assignment]
        try:
            with self.assertRaises(OSError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            os.replace = real_replace  # type: ignore[assignment]
        self.assertEqual(archive.read_bytes(), current)
        self.assertEqual(backup.read_bytes(), b"stale-previous")
        self.assertFalse(archive.with_name(archive.name + ".partial").exists())

    def test_a_tar_failure_removes_the_partial_archive(self) -> None:
        import tarfile

        model = self.world(grants=["operator.checkpoint"])
        archive = model.root / "checkpoint.tar"
        model.store.write_checkpoint(archive, actor="operator.duty")
        current = archive.read_bytes()
        partial = archive.with_name(archive.name + ".partial")
        original = tarfile.open

        def leave_partial(name: object, mode: str = "r", *_args: object, **_kwargs: object):
            Path(str(name)).write_bytes(b"partial-bytes")
            raise OSError("tar failed")

        tarfile.open = leave_partial  # type: ignore[assignment]
        try:
            with self.assertRaises(OSError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            tarfile.open = original  # type: ignore[assignment]
        self.assertEqual(archive.read_bytes(), current)
        self.assertFalse(partial.exists())
        self.assertFalse(archive.with_name(archive.name + ".previous").exists())

    def test_a_successful_checkpoint_removes_the_previous_backup(self) -> None:
        model = self.world(grants=["operator.checkpoint"])
        archive = model.root / "checkpoint.tar"
        model.store.write_checkpoint(archive, actor="operator.duty")
        model.store.retain_observation(CAPTURE, operator_id="operator.local")
        second = model.store.write_checkpoint(archive, actor="operator.duty")
        self.assertEqual(sha256_digest(archive.read_bytes()), second)
        self.assertFalse(archive.with_name(archive.name + ".previous").exists())
        self.assertFalse(archive.with_name(archive.name + ".partial").exists())

    def test_a_checkpoint_commit_failure_after_replace_restores_the_archive(self) -> None:
        model = self.world(grants=["operator.checkpoint"])
        archive = model.root / "checkpoint.tar"
        first = model.store.write_checkpoint(archive, actor="operator.duty")
        previous = archive.read_bytes()

        def fail_commit(self: Store) -> None:
            raise OSError("commit failed")

        model.store._commit_audit = fail_commit.__get__(model.store, Store)  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                model.store.write_checkpoint(archive, actor="operator.duty")
        finally:
            del model.store._commit_audit
        self.assertEqual(archive.read_bytes(), previous)
        self.assertEqual(sha256_digest(archive.read_bytes()), first)
        self.assertFalse(archive.with_name(archive.name + ".partial").exists())
        self.assertFalse(archive.with_name(archive.name + ".previous").exists())
        self.assertEqual(
            [event["subject_digest"] for event in model.store.audit_events() if event["tool"] == "operator.checkpoint"],
            [first],
        )
        self.assertTrue(model.store.journal_consistent())
