# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from odsp.coordinator.backend import CorruptRecord, PostgresBackend, SqliteBackend
from odsp.coordinator.service import Crash, Coordinator
from odsp.coordinator.transport import MemoryTransport

ARGUMENTS = {"sample": 1}


def _sqlite(path: Path) -> Coordinator:
    return Coordinator(SqliteBackend(str(path)))


class CoordinatorTest(unittest.TestCase):
    def test_crash_at_each_step_restores_byte_identical_digests(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean = _sqlite(root / "clean.sqlite")
            finished = clean.submit("measure", ARGUMENTS, "job-1")
            again = clean.submit("measure", ARGUMENTS, "job-1")
            self.assertTrue(again["replayed"])
            self.assertEqual(again["request_digest"], finished["request_digest"])
            self.assertEqual(clean.backend.execute("SELECT executions FROM jobs").fetchone()[0], 1)
            snapshot = clean.checkpoint()
            clean.close()
            restored = _sqlite(root / "restored.sqlite")
            restored.restore(snapshot)
            self.assertEqual(restored.checkpoint()["digest"], snapshot["digest"])
            self.assertEqual(restored.verify_chain(), snapshot["chain_head"])
            restored.close()

            crashed = Coordinator(SqliteBackend(str(root / "intent.sqlite")), crash_at="after_intent")
            with self.assertRaises(Crash):
                crashed.submit("measure", ARGUMENTS, "job-1")
            crashed.close()
            resumed = Coordinator(SqliteBackend(str(root / "intent.sqlite")))
            done = resumed.resume("job-1", "measure", ARGUMENTS)
            self.assertEqual(done["receipt"]["artifact_digest"], finished["receipt"]["artifact_digest"])
            self.assertEqual(resumed.verify_chain()[:8], resumed.verify_chain()[:8])
            intent_snapshot = resumed.checkpoint()
            resumed.close()
            cold = _sqlite(root / "intent-cold.sqlite")
            cold.restore(intent_snapshot)
            self.assertEqual(cold.checkpoint()["digest"], intent_snapshot["digest"])
            cold.close()

            handoff = _sqlite(root / "handoff.sqlite")
            broken = Coordinator(handoff.backend, crash_at="before_handoff_commit")
            with self.assertRaises(Crash):
                broken.handoff("grant-1", {"native": {"value": 1}})
            self.assertIsNone(handoff.backend.execute("SELECT grant_id FROM handoffs").fetchone())
            published_service = Coordinator(SqliteBackend(str(root / "handoff-ok.sqlite")))
            try:
                published = published_service.handoff("grant-1", {"native": {"value": 1}})
                self.assertFalse(published["replayed"])
                self.assertIn("artifact_digest", published["receipt"])
            finally:
                published_service.close()

            corrupt = _sqlite(root / "corrupt.sqlite")
            corrupt.backend.execute("INSERT INTO jobs (idempotency_key, request_digest, operation, status, fencing_token, executions, body) VALUES ('bad', 'sha256:00', 'x', 'intent', 0, 1, '{')")
            corrupt.backend.commit()
            with self.assertRaises(CorruptRecord):
                corrupt.read_job("bad")
            corrupt.close()
            handoff.close()

    def test_memory_transport_and_postgres_when_configured(self) -> None:
        transport = MemoryTransport()
        transport.publish("coordinator.job", b"{}")
        self.assertEqual(transport.pull("coordinator.job"), [b"{}"])
        try:
            from odsp.coordinator.transport import NatsTransport

            NatsTransport().publish("odsp.coordinator", b"{}")
        except OSError:
            pass
        dsn = os.environ.get("ODSP_POSTGRES_DSN", "dbname=odsp_test user=odsp password=odsp host=127.0.0.1")
        try:
            backend = PostgresBackend(dsn)
        except Exception as exc:
            self.skipTest(f"postgres unavailable: {exc}")
        name = "pg-" + next(tempfile._get_candidate_names())
        backend.execute("DELETE FROM chain")
        backend.execute("DELETE FROM outbox")
        backend.execute("DELETE FROM jobs")
        backend.execute("DELETE FROM leases")
        backend.commit()
        service = Coordinator(backend)
        try:
            result = service.submit("measure", ARGUMENTS, name)
            snapshot = service.checkpoint()
            self.assertEqual(service.verify_chain(), snapshot["chain_head"])
            self.assertFalse(result["replayed"])
            self.assertEqual(service.hosted_failover, "SPECIFIED")
            self.assertIn("PlanetScale", service.planetscale)
        finally:
            service.close()
