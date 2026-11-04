# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Checks that fail when the corresponding guard is removed."""

from __future__ import annotations

import sqlite3
import tarfile
from pathlib import Path

from odsp.canonical import sha256_digest
from odsp.coordinator.backend import SqliteBackend
from odsp.coordinator.service import Coordinator
from odsp.operator import main
from odsp.policy import load_policy
from odsp.refusals import DECISION_FORBIDDEN, MISSING_GRANT, RECOVERY_HOLD, STORE_UNSAFE, Refusal
from odsp.stages import prepare_stage
from odsp.store import JournalError, Store
from tests.support import CAPTURE, OdspTest


class MutationCheckTest(OdspTest):
    def test_review_resolve_requires_the_grant_and_audits_before_the_write(self) -> None:
        model = self.world(grants=["review.request"])
        evidence_id = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        review = model.facade.call("review_request", {"subject_id": evidence_id, "note": "hold"})
        operator = self.world(
            "operator.duty",
            grants=["operator.review_resolve"],
            store=model.store,
            root=model.root,
        )
        with self.assertRaises(Refusal) as missing:
            model.facade.resolve_review(review["review_id"], "accepted", "model attempt")
        self.assertEqual(missing.exception.code, MISSING_GRANT)
        self.assertEqual(model.store.get_review(review["review_id"], "model.survey")["status"], "pending")

        store = model.store
        original_record = store._record_audit

        def fail_review(**kwargs):
            if kwargs.get("tool") == "operator.review_resolve":
                raise OSError("injected")
            return original_record(**kwargs)

        store._record_audit = fail_review  # type: ignore[method-assign]
        try:
            with self.assertRaises(Exception):
                operator.facade.resolve_review(review["review_id"], "accepted", "operator decision")
        finally:
            store._record_audit = original_record  # type: ignore[method-assign]
        self.assertEqual(model.store.get_review(review["review_id"], "model.survey")["status"], "pending")
        receipt = operator.facade.resolve_review(review["review_id"], "accepted", "operator decision")
        self.assertEqual(receipt["status"], "accepted")
        event = [item for item in store.audit_events() if item["detail"].get("phase") == "before_resolve"][-1]
        self.assertEqual(event["principal_id"], "operator.duty")
        self.assertNotEqual(event["principal_id"], "operator.local")

    def test_a_principal_cannot_resolve_its_own_review(self) -> None:
        operator = self.world("operator.duty", grants=["operator.review_resolve"])
        operator.store.put_review(
            review_id="rev-self",
            principal_id="operator.duty",
            subject_digest="sha256:" + "ab" * 32,
            note="own review",
        )
        with self.assertRaises(Refusal) as caught:
            operator.facade.resolve_review("rev-self", "accepted", "operator decision")
        self.assertEqual(caught.exception.code, MISSING_GRANT)
        self.assertEqual(operator.store.get_review("rev-self", "operator.duty")["status"], "pending")

    def test_cli_retain_requires_the_operator_grant(self) -> None:
        model = self.world(grants=["capabilities.list"])
        payload = model.root / "capture.json"
        payload.write_text(__import__("json").dumps(CAPTURE), encoding="utf-8")
        refused = main(
            ["retain", "--policy", str(model.policy_path), "--evidence-root", str(model.store.root), "--payload", str(payload)]
        )
        self.assertEqual(refused, 2)
        self.assertEqual(model.store.list_visible("model.survey", kind="observation", limit=10, offset=0), [])
        operator = self.world("operator.duty", grants=["operator.retain"], store=model.store, root=model.root)
        accepted = main(
            ["retain", "--policy", str(operator.policy_path), "--evidence-root", str(model.store.root), "--payload", str(payload)]
        )
        self.assertEqual(accepted, 0)
        self.assertEqual(len(model.store.list_visible("model.survey", kind="observation", limit=10, offset=0)), 1)

    def test_restore_rejects_escaping_members_and_uses_the_data_filter(self) -> None:
        world = self.world(grants=["capabilities.list"])
        world.store.retain_observation(CAPTURE, operator_id="operator.local")
        archive = world.root / "good.tar"
        digest = world.store.write_checkpoint(archive)
        seen: list[object] = []
        original = tarfile.TarFile.extractall

        def extractall(self, path=".", members=None, *, numeric_owner=False, filter=None):
            seen.append(filter)
            return original(self, path, members, numeric_owner=numeric_owner, filter=filter)

        tarfile.TarFile.extractall = extractall  # type: ignore[method-assign]
        try:
            restored = Store.restore_checkpoint(archive, world.root / "restored", expected_digest=digest)
            self.addCleanup(restored.close)
        finally:
            tarfile.TarFile.extractall = original  # type: ignore[method-assign]
        self.assertEqual(seen, ["data"])

        def hostile(name: str, kind: bytes, link: str) -> None:
            path = world.root / (name.replace("/", "_") + ".tar")
            info = tarfile.TarInfo(name)
            info.type = kind
            info.linkname = link
            with tarfile.open(path, "w") as handle:
                handle.addfile(info)
            with self.assertRaises(Refusal) as caught:
                Store.restore_checkpoint(path, world.root / "escaped", expected_digest=sha256_digest(path.read_bytes()))
            self.assertEqual(caught.exception.code, STORE_UNSAFE)

        hostile("/tmp/odsp-absolute", tarfile.REGTYPE, "")
        hostile("blobs/../../odsp-parent", tarfile.REGTYPE, "")
        hostile("blobs/linked", tarfile.SYMTYPE, "/etc/hostname")
        hostile("blobs/hard", tarfile.LNKTYPE, "blobs/other")

    def test_checkpoint_truncates_the_wal_while_the_store_lock_is_held(self) -> None:
        world = self.world(grants=["capabilities.list"])
        world.store.retain_observation(CAPTURE, operator_id="operator.local")
        store = world.store
        state = {"held": False, "pragma_while_held": False}

        class RecordingLock:
            def __enter__(self):
                state["held"] = True
                return inner.__enter__()

            def __exit__(self, exc_type, exc, tb):
                state["held"] = False
                return inner.__exit__(exc_type, exc, tb)

        inner = store._lock
        store._lock = RecordingLock()  # type: ignore[assignment]

        def trace(sql: str) -> None:
            if "wal_checkpoint(TRUNCATE)" in sql:
                state["pragma_while_held"] = state["held"] is True

        store._db.set_trace_callback(trace)
        store.write_checkpoint(world.root / "checkpoint.tar")
        store._db.set_trace_callback(None)
        self.assertTrue(state["pragma_while_held"])

    def test_recovery_release_and_abandon_use_the_authenticated_actor(self) -> None:
        world = self.world("operator.duty", grants=["operator.recover"])
        plan = "sha256:" + "ab" * 32
        world.store.claim_run(attempt_key="held-release", plan_digest=plan, principal_id="model.survey")
        world.store.hold_for_recovery("held-release", actor="operator.duty")
        code = main(
            [
                "recovery",
                "release",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
                "--attempt-key",
                "held-release",
            ]
        )
        self.assertEqual(code, 0)
        released = world.store.get_run("held-release")
        self.assertIsNotNone(released)
        assert released is not None
        self.assertEqual(released["status"], "claimed")
        self.assertEqual(released["principal_id"], "operator.duty")
        release_audit = [item for item in world.store.audit_events() if item["detail"].get("phase") == "before_release"]
        self.assertEqual(release_audit[-1]["principal_id"], "operator.duty")

        world.store.claim_run(attempt_key="held-abandon", plan_digest=plan, principal_id="model.survey")
        world.store.hold_for_recovery("held-abandon", actor="operator.duty")
        # The released run above is claimed again under a new key.
        code = main(
            [
                "recovery",
                "abandon",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
                "--attempt-key",
                "held-abandon",
            ]
        )
        self.assertEqual(code, 0)
        abandoned = world.store.get_run("held-abandon")
        self.assertIsNotNone(abandoned)
        assert abandoned is not None
        self.assertEqual(abandoned["status"], "failed")
        abandon_audit = [item for item in world.store.audit_events() if item["detail"].get("phase") == "before_abandon"]
        self.assertEqual(abandon_audit[-1]["principal_id"], "operator.duty")
        self.assertNotIn("operator.local", [item["principal_id"] for item in abandon_audit])

    def test_hold_audits_before_the_update_as_the_authenticated_operator(self) -> None:
        world = self.world("operator.duty", grants=["operator.recover"])
        plan = "sha256:" + "cd" * 32
        world.store.claim_run(attempt_key="hold-me", plan_digest=plan, principal_id="model.survey")
        original = world.store._append_jsonl

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                world.store.hold_for_recovery("hold-me", actor="operator.duty")
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(world.store.get_run("hold-me")["status"], "claimed")
        self.assertFalse(any(item["detail"].get("phase") == "before_hold" for item in world.store.audit_events()))
        world.store._db.execute(
            "CREATE TRIGGER deny_hold BEFORE UPDATE ON runs "
            "WHEN NEW.status = 'recovery_hold' BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                world.store.hold_for_recovery("hold-me", actor="operator.duty")
        finally:
            world.store._db.execute("DROP TRIGGER deny_hold")
        self.assertEqual(world.store.get_run("hold-me")["status"], "claimed")
        self.assertFalse(any(item["detail"].get("phase") == "before_hold" for item in world.store.audit_events()))
        held = world.store.hold_for_recovery("hold-me", actor="operator.duty")
        self.assertEqual(held["owner"], "operator.duty")
        self.assertEqual(world.store.get_run("hold-me")["status"], "recovery_hold")
        world.store.claim_run(attempt_key="hold-cli", plan_digest=plan, principal_id="model.survey")
        code = main(
            [
                "recover",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
                "--attempt-key",
                "hold-cli",
            ]
        )
        self.assertEqual(code, 0)
        event = [item for item in world.store.audit_events() if item["detail"].get("attempt_key") == "hold-cli"][-1]
        self.assertEqual(event["principal_id"], "operator.duty")
        self.assertEqual(event["detail"].get("phase"), "before_hold")
        self.assertNotEqual(event["principal_id"], "operator.local")

    def test_submit_refuses_when_the_fencing_token_moves(self) -> None:
        root = self.world(grants=["capabilities.list"]).root
        service = Coordinator(SqliteBackend(str(root / "jobs.sqlite")))
        self.addCleanup(service.close)

        def move(name: str) -> int:
            service.backend.execute("UPDATE jobs SET fencing_token = 9 WHERE idempotency_key = ?", ("job-fence",))
            return 1

        service._lease = move  # type: ignore[method-assign]
        refused = service.submit("measure", {"sample": 1}, "job-fence")
        self.assertEqual(refused, {"status": "refused", "code": "fencing_token_mismatch", "authorizes_execution": False})
        self.assertIsNone(service.read_job("job-fence"))

    def test_begin_immediate_blocks_a_second_writer(self) -> None:
        root = self.world(grants=["capabilities.list"]).root
        path = str(root / "lock.sqlite")
        first = SqliteBackend(path)
        second = SqliteBackend(path)
        self.addCleanup(first.close)
        self.addCleanup(second.close)
        second._db.close()
        second._db = sqlite3.connect(path, timeout=0)
        first.begin_immediate()
        with self.assertRaises(sqlite3.OperationalError):
            second.begin_immediate()
        first.rollback()

    def test_checkpoint_and_decide_use_the_loaded_operator_policy(self) -> None:
        import json

        from odsp.policy import load_policy

        model = self.world(grants=["capabilities.list"])
        model.store.retain_observation(CAPTURE, operator_id="operator.local")
        denied = main(
            [
                "checkpoint",
                "--policy",
                str(model.policy_path),
                "--evidence-root",
                str(model.store.root),
                "--output",
                str(model.root / "denied.tar"),
            ]
        )
        self.assertEqual(denied, 2)
        self.assertFalse((model.root / "denied.tar").exists())
        operator = self.world(
            "operator.duty",
            grants=["operator.checkpoint", "operator.decision", "stage.result", "stage.verification"],
            store=model.store,
            root=model.root,
        )
        accepted = main(
            [
                "checkpoint",
                "--policy",
                str(operator.policy_path),
                "--evidence-root",
                str(model.store.root),
                "--output",
                str(model.root / "kept.tar"),
            ]
        )
        self.assertEqual(accepted, 0)
        self.assertTrue((model.root / "kept.tar").is_file())
        result = model.store.retain_stage(
            "result",
            "entity-1",
            {"schema": "odsp.computation_result.v1", "record_type": "result", "value": 1},
            actor="operator.duty",
            grants={"stage.result", "stage.verification", "operator.decision"},
        )
        verification = model.store.retain_stage(
            "verification",
            "entity-1",
            {"schema": "odsp.verification.v1", "record_type": "verification", "outcome": "held"},
            actor="operator.duty",
            grants={"stage.result", "stage.verification", "operator.decision"},
        )
        body = model.root / "decision.json"
        body.write_text(json.dumps({"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"}), encoding="utf-8")
        forged = model.store.retain_stage
        with self.assertRaises(Exception) as caught:
            forged(
                "decision",
                "entity-1",
                {"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"},
                actor="operator.duty",
                grants={"operator.decision", "stage.result", "stage.verification"},
                cited_results=[result["identity"]],
                cited_verifications=[verification["identity"]],
            )
        self.assertEqual(getattr(caught.exception, "code", None), "decision_forbidden")
        code = main(
            [
                "decide",
                "--policy",
                str(operator.policy_path),
                "--evidence-root",
                str(model.store.root),
                "--entity-id",
                "entity-1",
                "--body",
                str(body),
                "--cited-result",
                result["identity"],
                "--cited-verification",
                verification["identity"],
            ]
        )
        self.assertEqual(code, 0)
        policy = load_policy(operator.policy_path)
        self.assertTrue(policy.has("operator.decision"))
        self.assertTrue(any(row["stage"] == "decision" for row in model.store.list_stages()))

    def test_non_owner_without_review_resolve_cannot_resolve(self) -> None:
        owner = self.world(grants=["review.request"])
        evidence_id = owner.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        review = owner.facade.call("review_request", {"subject_id": evidence_id, "note": "hold"})
        stranger = self.world(
            "model.other",
            grants=["review.request"],
            store=owner.store,
            root=owner.root,
        )
        self.assertNotEqual(stranger.facade.policy.principal_id, owner.store.review_owner(review["review_id"]))
        self.assertFalse(stranger.facade.policy.has("operator.review_resolve"))
        before = [
            event for event in owner.store.audit_events() if event["detail"].get("phase") == "before_resolve"
        ]
        with self.assertRaises(Refusal) as caught:
            stranger.facade.resolve_review(review["review_id"], "accepted", "other attempt")
        self.assertEqual(caught.exception.code, MISSING_GRANT)
        self.assertEqual(owner.store.get_review(review["review_id"], "model.survey")["status"], "pending")
        after = [
            event for event in owner.store.audit_events() if event["detail"].get("phase") == "before_resolve"
        ]
        self.assertEqual(after, before)
        self.assertFalse(any(event["tool"] == "operator.review_resolve" and event["code"] is None for event in after))

    def test_decide_cli_refuses_before_the_store_when_the_grant_is_missing(self) -> None:
        clerk = self.world("operator.clerk", grants=["stage.result"])
        body = clerk.root / "decision.json"
        body.write_text('{"schema":"odsp.decision.v1","record_type":"decision","choice":"hold"}', encoding="utf-8")
        reached: list[str] = []
        original = Store.retain_stage

        def wrapper(self, stage, *args, **kwargs):
            reached.append(stage)
            return original(self, stage, *args, **kwargs)

        Store.retain_stage = wrapper  # type: ignore[method-assign]
        try:
            code = main(
                [
                    "decide",
                    "--policy",
                    str(clerk.policy_path),
                    "--evidence-root",
                    str(clerk.store.root),
                    "--entity-id",
                    "entity-1",
                    "--body",
                    str(body),
                    "--cited-result",
                    "sha256:" + "ab" * 32,
                    "--cited-verification",
                    "sha256:" + "cd" * 32,
                ]
            )
        finally:
            Store.retain_stage = original  # type: ignore[method-assign]
        self.assertEqual(code, 2)
        self.assertEqual(reached, [])
        self.assertFalse(any(row["stage"] == "decision" for row in clerk.store.list_stages()))

    def test_store_refuses_a_decision_when_the_loaded_policy_lacks_the_grant(self) -> None:
        world = self.world(grants=["capabilities.list"])
        result = world.store.retain_stage(
            "result",
            "entity-1",
            {"schema": "odsp.computation_result.v1", "record_type": "result", "value": 1},
            actor="operator.local",
            grants={"stage.result", "stage.verification"},
        )
        verification = world.store.retain_stage(
            "verification",
            "entity-1",
            {"schema": "odsp.verification.v1", "record_type": "verification", "outcome": "held"},
            actor="operator.local",
            grants={"stage.result", "stage.verification"},
        )
        clerk = self.world("operator.clerk", grants=["stage.result"], store=world.store, root=world.root)
        policy = load_policy(clerk.policy_path)
        self.assertFalse(policy.has("operator.decision"))
        with self.assertRaises(Refusal) as caught:
            world.store.retain_stage(
                "decision",
                "entity-1",
                {"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"},
                actor=policy.principal_id,
                grants={"operator.decision"},
                policy=policy,
                cited_results=[result["identity"]],
                cited_verifications=[verification["identity"]],
            )
        self.assertEqual(caught.exception.code, DECISION_FORBIDDEN)
        self.assertEqual(caught.exception.message, "A decision is written by a loaded operator policy.")
        self.assertFalse(any(row["stage"] == "decision" for row in world.store.list_stages()))

    def test_prepare_stage_refuses_a_decision_without_the_grant(self) -> None:
        with self.assertRaises(Refusal) as caught:
            prepare_stage(
                "decision",
                "entity-1",
                {"schema": "odsp.decision.v1", "record_type": "decision", "choice": "hold"},
                actor="operator.clerk",
                grants={"stage.result"},
                cited_results=["sha256:" + "ab" * 32],
                cited_verifications=["sha256:" + "cd" * 32],
            )
        self.assertEqual(caught.exception.code, DECISION_FORBIDDEN)

    def test_release_refuses_a_run_that_is_not_held(self) -> None:
        world = self.world(grants=["capabilities.list"])
        plan = "sha256:" + "ef" * 32
        mode, created = world.store.claim_run(attempt_key="still-claimed", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(mode, "execute")
        before = [event for event in world.store.audit_events() if event["detail"].get("phase") == "before_release"]
        with self.assertRaises(Refusal) as caught:
            world.store.release_recovery("still-claimed", actor="operator.duty")
        self.assertEqual(caught.exception.code, RECOVERY_HOLD)
        row = world.store.get_run("still-claimed")
        self.assertIsNotNone(row)
        assert row is not None
        self.assertEqual(row["status"], "claimed")
        self.assertEqual(row["principal_id"], "model.survey")
        self.assertEqual(row["created_at"], created)
        after = [event for event in world.store.audit_events() if event["detail"].get("phase") == "before_release"]
        self.assertEqual(after, before)
