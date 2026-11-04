# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
import shutil
from unittest.mock import patch
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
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
            self.fail("Postgres DSN is set but the coordinator could not connect: " + str(exc)[:180])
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

    def test_pull_refuses_a_bad_subject_before_connecting(self) -> None:
        from odsp.coordinator import transport

        attempted: list[object] = []

        def refuse(*args: object, **kwargs: object) -> object:
            attempted.append(args)
            raise AssertionError("pull opened a socket")

        original = transport.socket.create_connection
        transport.socket.create_connection = refuse  # type: ignore[method-assign]
        try:
            with self.assertRaises(ValueError) as caught:
                transport.NatsTransport().pull("bad subject")
            self.assertEqual(str(caught.exception), "invalid nats subject")
        finally:
            transport.socket.create_connection = original  # type: ignore[method-assign]
        self.assertEqual(attempted, [])

    def test_nats_pull_reads_a_body_when_a_local_server_is_present(self) -> None:
        from odsp.coordinator.transport import NatsTransport

        binary = shutil.which("nats-server")
        if not binary:
            self.skipTest("BLOCKED nats-server release binary is not present. This is not production transport. C5 stays blocked.")
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        server = subprocess.Popen(
            [binary, "-a", "127.0.0.1", "-p", str(port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        url = f"nats://127.0.0.1:{port}"
        try:
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                        break
                except OSError:
                    if server.poll() is not None:
                        self.fail("nats-server exited")
                    time.sleep(0.02)
            else:
                self.fail("nats-server did not accept a connection")
            found: dict[str, list[bytes]] = {}

            def subscribe() -> None:
                found["messages"] = NatsTransport(url).pull("coordinator.job")

            worker = threading.Thread(target=subscribe)
            worker.start()
            time.sleep(0.15)
            NatsTransport(url).publish("coordinator.job", b"{}")
            worker.join(timeout=2)
            self.assertFalse(worker.is_alive())
            self.assertEqual(found["messages"], [b"{}"])
        finally:
            server.terminate()
            server.wait(timeout=2)


class PostgresFailureTest(unittest.TestCase):
    def test_a_set_dsn_that_cannot_connect_fails_instead_of_skipping(self) -> None:
        case = CoordinatorTest("test_memory_transport_and_postgres_when_configured")
        with patch.dict(os.environ, {"ODSP_POSTGRES_DSN": "dbname=odsp_missing host=127.0.0.1"}):
            with patch("odsp.coordinator.backend.PostgresBackend", side_effect=OSError("down")):
                result = unittest.TestResult()
                case.run(result)
        self.assertEqual(result.skipped, [])
        self.assertEqual(len(result.failures), 1)
        self.assertIn("Postgres DSN is set but the coordinator could not connect", result.failures[0][1])

    def test_an_unset_dsn_is_the_only_postgres_skip(self) -> None:
        case = CoordinatorTest("test_memory_transport_and_postgres_when_configured")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ODSP_POSTGRES_DSN", None)
            result = unittest.TestResult()
            case.run(result)
        self.assertTrue(result.wasSuccessful())
        self.assertEqual(len(result.skipped), 1)
        self.assertIn("BLOCKED ODSP_POSTGRES_DSN is not set", result.skipped[0][1])
