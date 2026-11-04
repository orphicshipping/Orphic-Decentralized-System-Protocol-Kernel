# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from odsp.coordinator.backend import CorruptRecord, PostgresBackend, SqliteBackend
from odsp.coordinator.service import Crash, Coordinator, _canonical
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
            self.assertEqual(resumed.verify_chain(), resumed.checkpoint()["chain_head"])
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

    def test_publish_crash_readds_outbox_and_stale_fence_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clean = _sqlite(root / "clean.sqlite")
            finished = clean.submit("measure", ARGUMENTS, "job-1")
            clean.close()

            crashed = Coordinator(SqliteBackend(str(root / "publish.sqlite")), crash_at="after_publish")
            with self.assertRaises(Crash):
                crashed.submit("measure", ARGUMENTS, "job-1")
            crashed.close()
            opened = SqliteBackend(str(root / "publish.sqlite"))
            self.assertEqual(int(opened.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]), 0)
            opened.close()
            resumed = Coordinator(SqliteBackend(str(root / "publish.sqlite")))
            done = resumed.resume("job-1", "measure", ARGUMENTS)
            self.assertTrue(done["replayed"])
            self.assertEqual(done["receipt"]["artifact_digest"], finished["receipt"]["artifact_digest"])
            self.assertEqual(int(resumed.backend.execute("SELECT COUNT(*) FROM outbox").fetchone()[0]), 1)
            self.assertEqual(resumed.verify_chain(), resumed.checkpoint()["chain_head"])
            resumed.close()

            stale = _sqlite(root / "stale.sqlite")
            stale.backend.execute(
                "INSERT INTO jobs (idempotency_key, request_digest, operation, status, fencing_token, executions, body) VALUES (?, ?, ?, ?, ?, ?, ?)",
                ("job-stale", "sha256:" + "ab" * 32, "measure", "intent", 4, 1, '{"schema":"odsp.coordinator-intent.v1","status":"intent"}'),
            )
            stale.backend.commit()
            refused = stale.resume("job-stale", "measure", ARGUMENTS)
            self.assertEqual(refused, {"status": "refused", "code": "fencing_token_mismatch", "authorizes_execution": False})
            self.assertEqual(int(stale.backend.execute("SELECT fencing_token FROM jobs WHERE idempotency_key = 'job-stale'").fetchone()[0]), 4)
            stale.close()

            duplicate = _sqlite(root / "duplicate.sqlite")
            real = duplicate.backend.execute

            def clash(sql: str, params: tuple = ()) -> object:
                if sql.startswith("INSERT INTO jobs"):
                    raise sqlite3.IntegrityError("UNIQUE constraint failed: jobs.idempotency_key")
                return real(sql, params)

            duplicate.backend.execute = clash  # type: ignore[method-assign]
            envelope = duplicate.submit("measure", ARGUMENTS, "job-dup")
            self.assertEqual(envelope["status"], "refused")
            self.assertEqual(envelope["code"], "idempotency_conflict")
            self.assertFalse(envelope["authorizes_execution"])
            duplicate.close()

            prefixed = _sqlite(root / "prefix.sqlite")
            finished_short = prefixed.submit("measure", ARGUMENTS, "job")
            exact_body = _canonical({"key": "job", "digest": finished_short["request_digest"]}).decode("ascii")
            prefixed.backend.execute("DELETE FROM outbox WHERE body = ?", (exact_body,))
            prefixed.backend.execute(
                "INSERT INTO outbox (seq, subject, body) VALUES (99, 'coordinator.job', ?)",
                (_canonical({"key": "job-extra", "digest": finished_short["request_digest"]}).decode("ascii"),),
            )
            prefixed.backend.commit()
            self.assertEqual(int(prefixed.backend.execute("SELECT COUNT(*) FROM outbox WHERE body = ?", (exact_body,)).fetchone()[0]), 0)
            prefixed.resume("job", "measure", ARGUMENTS)
            exact = prefixed.backend.execute(
                "SELECT COUNT(*) FROM outbox WHERE subject = 'coordinator.job' AND body = ?",
                (exact_body,),
            ).fetchone()[0]
            self.assertEqual(int(exact), 1)
            prefixed.close()

    def test_memory_transport_and_postgres_when_configured(self) -> None:
        transport = MemoryTransport()
        transport.publish("coordinator.job", b"{}")
        self.assertEqual(transport.pull("coordinator.job"), [b"{}"])
        from odsp.coordinator.transport import NatsTransport

        with self.assertRaises(ValueError):
            NatsTransport().publish("bad subject", b"{}")
        dsn = os.environ.get("ODSP_POSTGRES_DSN")
        if not dsn:
            self.skipTest("BLOCKED ODSP_POSTGRES_DSN is not set; Postgres is not contacted")
        schema = "odsp_fix6"
        try:
            backend = PostgresBackend(dsn, schema=schema)
        except Exception as exc:
            self.skipTest("BLOCKED postgres unavailable: " + str(exc)[:180])
        name = "pg-" + next(tempfile._get_candidate_names())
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
            drop = PostgresBackend(dsn, create=False)
            try:
                drop.execute(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
                drop.commit()
            finally:
                drop.close()
