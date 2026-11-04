# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from odsp.coordinator.backend import SqliteBackend
from odsp.coordinator.service import Crash, Coordinator
from tests.support import OdspTest

ARGUMENTS = {"sample": 1}


def _open(path: Path, *, crash_at: str | None = None) -> Coordinator:
    return Coordinator(SqliteBackend(str(path)), crash_at=crash_at)


def _operator_receipt(path: Path) -> dict:
    return json.loads(Path(str(path) + ".receipt.json").read_text(encoding="utf-8"))


class CharterCoordinatorTest(OdspTest):
    def test_a_second_holder_is_refused_before_another_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = _open(root / "exclusive.sqlite")
            first = service.hold_exclusive("gauge")
            self.assertTrue(first["held"])
            self.assertFalse(first["authorizes_execution"])
            inserts: list[str] = []
            real = service.backend.execute

            def watch(sql: str, params: tuple = ()) -> object:
                if sql.startswith("INSERT INTO exclusives"):
                    inserts.append(sql)
                return real(sql, params)

            service.backend.execute = watch  # type: ignore[method-assign]
            second = service.hold_exclusive("gauge")
            self.assertEqual(second["code"], "exclusive_resource_busy")
            self.assertFalse(second["authorizes_execution"])
            self.assertEqual(inserts, [])
            self.assertEqual(int(real("SELECT COUNT(*) FROM exclusives").fetchone()[0]), 1)
            snapshot = service.checkpoint()
            service.close()
            restored = _open(root / "restored.sqlite")
            restored.restore(snapshot, _operator_receipt(root / "exclusive.sqlite"))
            self.assertEqual(restored.checkpoint()["digest"], snapshot["digest"])
            again = restored.hold_exclusive("gauge")
            self.assertEqual(again["code"], "exclusive_resource_busy")
            restored.close()

    def test_a_lost_intent_is_recorded_and_a_published_job_is_not(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            crashed = _open(root / "lost.sqlite", crash_at="after_intent")
            with self.assertRaises(Crash):
                crashed.submit("measure", ARGUMENTS, "job-1")
            crashed.close()
            service = _open(root / "lost.sqlite")
            lost = service.recover_lost("job-1")
            self.assertEqual(lost["status"], "failed")
            self.assertEqual(lost["error"], "worker_lost")
            self.assertFalse(lost["authorizes_execution"])
            self.assertEqual(int(service.backend.execute("SELECT executions FROM jobs").fetchone()[0]), 1)
            self.assertEqual(int(service.backend.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]), 0)
            stored = service.read_job("job-1")
            assert stored is not None
            self.assertNotIn("receipt", stored)
            self.assertEqual(stored["status"], "failed")
            service.close()

            published = _open(root / "published.sqlite")
            finished = published.submit("measure", ARGUMENTS, "job-2")
            self.assertIn("receipt", finished)
            updates: list[str] = []
            real = published.backend.execute

            def watch(sql: str, params: tuple = ()) -> object:
                if sql.startswith("UPDATE jobs"):
                    updates.append(sql)
                return real(sql, params)

            published.backend.execute = watch  # type: ignore[method-assign]
            refused = published.recover_lost("job-2")
            self.assertEqual(refused["code"], "not_a_lost_intent")
            self.assertFalse(refused["authorizes_execution"])
            self.assertEqual(updates, [])
            kept = published.read_job("job-2")
            assert kept is not None
            self.assertEqual(kept["status"], "running")
            self.assertEqual(kept["receipt"]["artifact_digest"], finished["receipt"]["artifact_digest"])
            self.assertEqual(published.hosted_failover, "SPECIFIED")
            self.assertIn("PlanetScale", published.planetscale)
            published.close()

    def test_restore_refuses_a_snapshot_missing_exclusives(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            service = _open(root / "source.sqlite")
            snapshot = service.checkpoint()
            service.close()
            del snapshot["exclusives"]
            restored = _open(root / "restored.sqlite")
            with self.assertRaises(ValueError) as caught:
                restored.restore(snapshot, _operator_receipt(root / "source.sqlite"))
            self.assertEqual(str(caught.exception), "checkpoint is missing exclusives")
            restored.close()

    def test_exclusives_are_part_of_the_checkpoint_digest(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = _open(Path(tmp) / "digest.sqlite")
            before = service.checkpoint()
            service.backend.execute(
                "INSERT INTO exclusives (name, holder) VALUES (?, ?)",
                ("gauge", "coordinator"),
            )
            service.backend.commit()
            after = service.checkpoint()
            self.assertEqual(after["exclusives"], [("gauge", "coordinator")])
            self.assertNotEqual(before["digest"], after["digest"])
            self.assertEqual(before["chain"], after["chain"])
            service.close()

    def test_a_bad_exclusive_name_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = _open(Path(tmp) / "name.sqlite")
            with self.assertRaises(ValueError) as caught:
                service.hold_exclusive("not-a-name")
            self.assertEqual(str(caught.exception), "exclusive resource name is not usable")
            self.assertEqual(int(service.backend.execute("SELECT COUNT(*) FROM exclusives").fetchone()[0]), 0)
            service.close()
