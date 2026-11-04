# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import inspect
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path

from odsp.coordinator.backend import CorruptRecord, PostgresBackend, SqliteBackend
from odsp.coordinator.service import RECEIPT_SCHEMA, Crash, Coordinator, _canonical, checkpoint_digest
from odsp.coordinator.transport import MemoryTransport

ARGUMENTS = {"sample": 1}


def _sqlite(path: Path) -> Coordinator:
    return Coordinator(SqliteBackend(str(path)))


def _operator_receipt(path: Path) -> dict:
    """The receipt written at checkpoint time. It is not the snapshot file."""
    return json.loads(Path(str(path) + ".receipt.json").read_text(encoding="utf-8"))


def _table_rows(backend: SqliteBackend) -> dict[str, list[tuple]]:
    queries = {
        "jobs": "SELECT idempotency_key, request_digest, operation, status, fencing_token, executions, body FROM jobs ORDER BY idempotency_key",
        "chain": "SELECT seq, previous_hash, record_hash, payload FROM chain ORDER BY seq",
        "outbox": "SELECT seq, subject, body FROM outbox ORDER BY seq",
        "leases": "SELECT name, token, holder FROM leases ORDER BY name",
        "handoffs": "SELECT grant_id, artifact, receipt FROM handoffs ORDER BY grant_id",
        "exclusives": "SELECT name, holder FROM exclusives ORDER BY name",
    }
    return {name: [tuple(row) for row in backend.execute(sql).fetchall()] for name, sql in queries.items()}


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
            restored.restore(snapshot, _operator_receipt(root / "clean.sqlite"))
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
            cold.restore(intent_snapshot, _operator_receipt(root / "intent.sqlite"))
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


class RestoreIntegrityTest(unittest.TestCase):
    def _snapshot(self, root: Path) -> tuple[Coordinator, dict, dict]:
        source = _sqlite(root / "source.sqlite")
        source.submit("measure", ARGUMENTS, "job-a")
        source.submit("measure", {"sample": 2}, "job-b")
        source.hold_exclusive("gauge")
        source.handoff("grant-1", {"native": {"value": 1}})
        snapshot = source.checkpoint()
        receipt = _operator_receipt(root / "source.sqlite")
        source.close()
        return source, snapshot, receipt

    def test_a_valid_restore_matches_the_operator_receipt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _source, snapshot, receipt = self._snapshot(root)
            restored = _sqlite(root / "restored.sqlite")
            restored.restore(snapshot, receipt)
            self.assertEqual(restored.checkpoint()["digest"], receipt["digest"])
            self.assertEqual(restored.verify_chain(), receipt["chain_head"])
            restored.close()
            self.assertEqual(
                set(receipt),
                {"schema", "digest", "chain_head"},
            )
            self.assertEqual(receipt["schema"], RECEIPT_SCHEMA)
            self.assertTrue(receipt["digest"].startswith("sha256:") and len(receipt["digest"]) == 71)
            self.assertEqual(receipt["chain_head"], snapshot["chain_head"])

    def test_a_bad_receipt_schema_or_digest_writes_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _source, snapshot, receipt = self._snapshot(root)
            prior = _sqlite(root / "prior.sqlite")
            prior.submit("measure", {"kept": True}, "keep-me")
            before_rows = _table_rows(prior.backend)
            before_bytes = Path(prior.backend.path).read_bytes()
            cases = {
                "schema": {**receipt, "schema": "odsp.other"},
                "not a receipt": ["not", "a", "receipt"],
                "missing digest": {key: value for key, value in receipt.items() if key != "digest"},
                "short digest": {**receipt, "digest": "sha256:abc"},
                "bare digest": {**receipt, "digest": "ab" * 32},
                "non-hex digest": {**receipt, "digest": "sha256:" + "zz" * 32},
            }
            expected = {
                "schema": "checkpoint receipt is not operator-held",
                "not a receipt": "checkpoint receipt is not operator-held",
                "missing digest": "checkpoint receipt digest is missing",
                "short digest": "checkpoint receipt digest is missing",
                "bare digest": "checkpoint receipt digest is missing",
                "non-hex digest": "checkpoint receipt digest is missing",
            }
            for name, bad in cases.items():
                with self.subTest(name=name):
                    with self.assertRaises(ValueError) as caught:
                        prior.restore(snapshot, bad)
                    self.assertEqual(str(caught.exception), expected[name])
                    self.assertEqual(_table_rows(prior.backend), before_rows)
                    self.assertEqual(Path(prior.backend.path).read_bytes(), before_bytes)
            tampered_head = {**receipt, "chain_head": "0" * 64}
            with self.assertRaises(ValueError) as head_error:
                prior.restore(snapshot, tampered_head)
            self.assertEqual(str(head_error.exception), "restored chain head differs")
            self.assertEqual(_table_rows(prior.backend), before_rows)
            self.assertEqual(Path(prior.backend.path).read_bytes(), before_bytes)
            prior.close()

    def test_memory_and_postgres_write_no_receipt_file(self) -> None:
        self.assertNotIn("self.path", inspect.getsource(PostgresBackend.__init__))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            previous = Path.cwd()
            os.chdir(root)
            try:
                memory = Coordinator(SqliteBackend(":memory:"))
                memory.checkpoint()
                memory.close()

                class NoPath:
                    pass

                Coordinator(NoPath())._write_receipt(
                    {"schema": RECEIPT_SCHEMA, "digest": "sha256:" + "ab" * 32, "chain_head": "head"}
                )
                self.assertEqual(list(root.glob("*.receipt.json")), [])
            finally:
                os.chdir(previous)

    def test_tampering_each_covered_table_writes_nothing(self) -> None:
        fields = {
            "jobs": lambda snapshot: snapshot["jobs"].__setitem__(0, _replaced(snapshot["jobs"][0], 1, "sha256:" + "ab" * 32)),
            "outbox": lambda snapshot: snapshot["outbox"].__setitem__(0, _replaced(snapshot["outbox"][0], 2, "{\"tampered\":true}")),
            "exclusives": lambda snapshot: snapshot["exclusives"].__setitem__(0, ("gauge", "other")),
            "chain": lambda snapshot: snapshot["chain"].__setitem__(0, _replaced(snapshot["chain"][0], 3, snapshot["chain"][0][3] + " ")),
            "leases": lambda snapshot: snapshot["leases"].__setitem__(0, _replaced(snapshot["leases"][0], 1, 99)),
            "handoffs": lambda snapshot: snapshot["handoffs"].__setitem__(
                0, _replaced(snapshot["handoffs"][0], 1, '{"tampered":true}')
            ),
        }
        for name, tamper in fields.items():
            with self.subTest(name=name):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    _source, snapshot, receipt = self._snapshot(root)
                    prior = _sqlite(root / "prior.sqlite")
                    prior.submit("measure", {"kept": True}, "keep-me")
                    prior.backend.commit()
                    before_rows = _table_rows(prior.backend)
                    before_bytes = Path(prior.backend.path).read_bytes()
                    tamper(snapshot)
                    snapshot["digest"] = checkpoint_digest(snapshot)
                    with self.assertRaises(ValueError) as caught:
                        prior.restore(snapshot, receipt)
                    self.assertEqual(str(caught.exception), "checkpoint does not match the operator receipt")
                    self.assertEqual(_table_rows(prior.backend), before_rows)
                    self.assertEqual(Path(prior.backend.path).read_bytes(), before_bytes)
                    prior.close()

    def test_a_failure_mid_restore_rolls_back(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _source, snapshot, receipt = self._snapshot(root)
            prior = _sqlite(root / "prior.sqlite")
            prior.submit("measure", {"kept": True}, "keep-me")
            before_rows = _table_rows(prior.backend)
            before_bytes = Path(prior.backend.path).read_bytes()
            real = prior.backend.execute

            def inject(sql: str, params: tuple = ()) -> object:
                if sql.startswith("INSERT INTO chain"):
                    raise RuntimeError("injected")
                return real(sql, params)

            prior.backend.execute = inject  # type: ignore[method-assign]
            with self.assertRaises(RuntimeError) as caught:
                prior.restore(snapshot, receipt)
            self.assertEqual(str(caught.exception), "injected")
            prior.backend.execute = real  # type: ignore[method-assign]
            self.assertEqual(_table_rows(prior.backend), before_rows)
            self.assertEqual(Path(prior.backend.path).read_bytes(), before_bytes)
            prior.close()
            reopened = _sqlite(root / "prior.sqlite")
            self.assertEqual(_table_rows(reopened.backend), before_rows)
            reopened.close()


def _replaced(row: tuple, index: int, value: object) -> tuple:
    items = list(row)
    items[index] = value
    return tuple(items)
