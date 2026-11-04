# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import sqlite3
from pathlib import Path

from odsp.operator import main
from odsp.refusals import RECOVERY_HOLD
from odsp.store import Store
from tests.support import CAPTURE, REPO, OdspTest


class OperatorDurabilityTest(OdspTest):
    def test_checkpoint_restores_the_same_digest_and_chain(self) -> None:
        world = self.world(grants=["capabilities.list"])
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        world.store.audit(
            principal_id="model.survey",
            kind="retain",
            tool="operator.retain",
            code=None,
            subject_digest=evidence_id,
            detail={"marker": "checkpoint"},
        )
        archive = world.root / "checkpoint.tar"
        digest = world.store.write_checkpoint(archive)
        with self.assertRaises(Exception) as bad:
            Store.restore_checkpoint(archive, world.root / "bad", expected_digest="sha256:" + "00" * 32)
        self.assertEqual(getattr(bad.exception, "code", None), "digest_mismatch")
        restored = Store.restore_checkpoint(archive, world.root / "restored", expected_digest=digest)
        self.addCleanup(restored.close)
        self.assertEqual(restored.read_blob(evidence_id), world.store.read_blob(evidence_id))
        blob = world.store.blob_path(evidence_id)
        blob.unlink()
        blob.symlink_to("/etc/hostname")
        with self.assertRaises(Exception) as linked:
            world.store.read_blob(evidence_id)
        self.assertEqual(getattr(linked.exception, "code", None), "store_unsafe")
        self.assertTrue(restored.journal_consistent())

    def test_recovery_hold_is_not_resumed(self) -> None:
        world = self.world(grants=["capabilities.list"])
        plan = "sha256:" + "ab" * 32
        mode, _created = world.store.claim_run(attempt_key="stuck", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(mode, "execute")
        held = world.store.hold_for_recovery("stuck", actor="operator.duty")
        self.assertEqual(held["status"], "recovery_hold")
        with self.assertRaises(Exception) as caught:
            world.store.claim_run(attempt_key="stuck", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(getattr(caught.exception, "code", None), RECOVERY_HOLD)

    def test_operator_view_does_not_resolve_and_uid_split_is_documented(self) -> None:
        text = (REPO / "docs" / "OPERATOR.md").read_text(encoding="utf-8")
        self.assertIn("BLOCKED", text)
        self.assertIn("second uid", text)
        self.assertIn("review-resolve", text)
        world = self.world(grants=["review.request"])
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        review = world.facade.call("review_request", {"subject_id": evidence_id, "note": "hold"})
        output = world.root / "reviews.html"
        from odsp.operator import main

        code = main(
            [
                "review-view",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
                "--output",
                str(output),
            ]
        )
        self.assertEqual(code, 0)
        html = output.read_text(encoding="utf-8")
        self.assertIn(review["review_id"], html)
        self.assertNotIn("<form", html)
        self.assertTrue(Path(output).is_file())
        refused = main(
            [
                "review",
                "resolve",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
                "--review-id",
                review["review_id"],
                "--outcome",
                "accepted",
                "--note",
                "operator decision",
            ]
        )
        self.assertEqual(refused, 2)
        self.assertEqual(world.store.review_owner(review["review_id"]), "model.survey")
        self.assertEqual(world.store.get_review(review["review_id"], "model.survey")["status"], "pending")
        retained = main(
            ["retain", "--policy", str(world.policy_path), "--evidence-root", str(world.store.root), "--payload", str(world.policy_path)]
        )
        self.assertEqual(retained, 2)
        html = output.read_text(encoding="utf-8")
        self.assertNotIn("<form", html)

    def test_operator_main_closes_the_store(self) -> None:
        world = self.world(grants=["capabilities.list"])
        created: list[Store] = []
        original = Store.__init__

        def remember(store: Store, root: Path) -> None:
            original(store, root)
            created.append(store)

        Store.__init__ = remember  # type: ignore[method-assign]
        try:
            code = main(["audit", "--policy", str(world.policy_path), "--evidence-root", str(world.store.root)])
        finally:
            Store.__init__ = original  # type: ignore[method-assign]
        self.assertEqual(code, 0)
        self.assertEqual(len(created), 1)
        with self.assertRaises(sqlite3.ProgrammingError):
            created[0]._db.execute("SELECT 1")
