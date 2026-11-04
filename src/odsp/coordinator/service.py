# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Claim intent, fencing, idempotency, outbox, and checkpoints.

Adapted from the pilot src/ciw/coordinator.py semantics. A crash between
committed steps is recovered from the checkpoint. Artifact publication and
its receipt commit together. Hosted failover and PlanetScale are specified
only and are not provisioned.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from odsp.coordinator.backend import CorruptRecord, loads

GENESIS = hashlib.sha256(b"odsp.coordinator-chain.v1").hexdigest()
HOSTED_FAILOVER = "SPECIFIED"
PLANETSCALE = "SPECIFIED PlanetScale owner decision; nothing is provisioned"
# The digest covers the whole checkpoint. chain_head is included. The digest
# field itself is not: restore trusts the operator receipt, not that field.
_CHECKPOINT_FIELDS = ("jobs", "chain", "outbox", "leases", "handoffs", "exclusives", "chain_head")
RECEIPT_SCHEMA = "odsp.coordinator-checkpoint-receipt.v1"


class Crash(Exception):
    def __init__(self, step: str) -> None:
        super().__init__(step)
        self.step = step


def _canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")


def _digest(value: Any) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value)).hexdigest()


def checkpoint_digest(snapshot: dict[str, Any]) -> str:
    """Digest of the checkpoint body. This does not read snapshot['digest']."""
    return _digest({key: snapshot[key] for key in _CHECKPOINT_FIELDS})


def _chain_head_of(rows: list[tuple]) -> str:
    previous = GENESIS
    last = GENESIS
    for _seq, previous_hash, record_hash, payload in rows:
        if previous_hash != previous:
            raise ValueError("coordinator chain previous hash differs")
        actual = hashlib.sha256(previous.encode() + payload.encode("ascii")).hexdigest()
        if actual != record_hash:
            raise ValueError("coordinator chain record hash differs")
        previous = record_hash
        last = record_hash
    return last


def _refused(code: str) -> dict[str, Any]:
    return {"status": "refused", "code": code, "authorizes_execution": False}


def _integrity(exc: BaseException) -> bool:
    return type(exc).__name__ == "IntegrityError" or isinstance(exc, sqlite3.IntegrityError)


class Coordinator:
    def __init__(self, backend: Any, *, crash_at: str | None = None) -> None:
        self.backend = backend
        self.crash_at = crash_at
        self.hosted_failover = HOSTED_FAILOVER
        self.planetscale = PLANETSCALE

    def close(self) -> None:
        self.backend.close()

    def _maybe_crash(self, step: str, *, commit: bool = True) -> None:
        if self.crash_at == step:
            if commit:
                self.backend.commit()
            else:
                self.backend.rollback()
            raise Crash(step)

    def _next_seq(self, table: str) -> int:
        cursor = self.backend.execute(f"SELECT COALESCE(MAX(seq), 0) + 1 FROM {table}")
        return int(cursor.fetchone()[0])

    def _append(self, payload: dict[str, Any]) -> str:
        cursor = self.backend.execute("SELECT record_hash FROM chain ORDER BY seq DESC LIMIT 1")
        row = cursor.fetchone()
        previous = row[0] if row else GENESIS
        raw = _canonical(payload)
        record_hash = hashlib.sha256(previous.encode() + raw).hexdigest()
        self.backend.execute(
            "INSERT INTO chain (seq, previous_hash, record_hash, payload) VALUES (?, ?, ?, ?)",
            (self._next_seq("chain"), previous, record_hash, raw.decode("ascii")),
        )
        return record_hash

    def verify_chain(self) -> str:
        cursor = self.backend.execute("SELECT previous_hash, record_hash, payload FROM chain ORDER BY seq")
        previous = GENESIS
        last = GENESIS
        for previous_hash, record_hash, payload in cursor.fetchall():
            if previous_hash != previous:
                raise ValueError("coordinator chain previous hash differs")
            actual = hashlib.sha256(previous.encode() + payload.encode("ascii")).hexdigest()
            if actual != record_hash:
                raise ValueError("coordinator chain record hash differs")
            previous = record_hash
            last = record_hash
        return last

    def read_job(self, key: str) -> dict[str, Any] | None:
        cursor = self.backend.execute("SELECT body FROM jobs WHERE idempotency_key = ?", (key,))
        row = cursor.fetchone()
        if row is None:
            return None
        return loads(row[0])

    def submit(self, operation: str, arguments: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        digest = _digest({"operation": operation, "arguments": arguments})
        self.backend.begin_immediate()
        existing = self.read_job(idempotency_key)
        if existing is not None:
            self.backend.commit()
            if existing["request_digest"] != digest:
                raise ValueError("idempotency_key_conflict")
            replay = dict(existing)
            replay["replayed"] = True
            replay["authorizes_execution"] = False
            return replay
        intent = {
            "schema": "odsp.coordinator-intent.v1",
            "operation": operation,
            "request_digest": digest,
            "status": "intent",
            "executions": 1,
            "authorizes_execution": False,
        }
        try:
            self.backend.execute(
                "INSERT INTO jobs (idempotency_key, request_digest, operation, status, fencing_token, executions, body) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (idempotency_key, digest, operation, "intent", 0, 1, _canonical(intent).decode("ascii")),
            )
        except Exception as exc:
            if not _integrity(exc):
                raise
            self.backend.rollback()
            return _refused("idempotency_conflict")
        self._append({"step": "intent", "key": idempotency_key, "digest": digest})
        self._maybe_crash("after_intent")
        token = self._lease(idempotency_key)
        if token is None:
            return _refused("fencing_token_mismatch")
        artifact = {**intent, "status": "running", "fencing_token": token}
        receipt = {
            "schema": "odsp.coordinator-receipt.v1",
            "request_digest": digest,
            "fencing_token": token,
            "artifact_digest": _digest(artifact),
        }
        published = {"status": "running", "request_digest": digest, "artifact": artifact, "receipt": receipt}
        # One transaction publishes the artifact body and the receipt.
        updated = self.backend.execute(
            "UPDATE jobs SET status = ?, fencing_token = ?, body = ? WHERE idempotency_key = ? AND fencing_token = ?",
            ("running", token, _canonical(published).decode("ascii"), idempotency_key, 0),
        )
        if updated.rowcount != 1:
            self.backend.rollback()
            return _refused("fencing_token_mismatch")
        self._append({"step": "publish", "key": idempotency_key, "artifact_digest": receipt["artifact_digest"]})
        self.backend.commit()
        self._maybe_crash("after_publish")
        self.backend.begin_immediate()
        self.backend.execute(
            "INSERT INTO outbox (seq, subject, body) VALUES (?, ?, ?)",
            (self._next_seq("outbox"), "coordinator.job", _canonical({"key": idempotency_key, "digest": digest}).decode("ascii")),
        )
        self._append({"step": "outbox", "key": idempotency_key})
        self.backend.commit()
        finished = self.read_job(idempotency_key)
        assert finished is not None
        return {**finished, "replayed": False, "authorizes_execution": False}

    def _lease(self, name: str) -> int | None:
        """Compare-and-swap the lease. None means the token moved and the transaction was rolled back."""
        cursor = self.backend.execute("SELECT token FROM leases WHERE name = ?", (name,))
        row = cursor.fetchone()
        if row is None:
            try:
                self.backend.execute(
                    "INSERT INTO leases (name, token, holder) VALUES (?, ?, ?)",
                    (name, 1, "coordinator"),
                )
            except Exception as exc:
                if not _integrity(exc):
                    raise
                self.backend.rollback()
                return None
            return 1
        previous = int(row[0])
        token = previous + 1
        updated = self.backend.execute(
            "UPDATE leases SET token = ? WHERE name = ? AND token = ?",
            (token, name, previous),
        )
        if updated.rowcount != 1:
            self.backend.rollback()
            return None
        return token

    def handoff(self, grant_id: str, artifact: dict[str, Any]) -> dict[str, Any]:
        """Read the existing grant and write artifact plus receipt under one lock."""
        self.backend.begin_immediate()
        cursor = self.backend.execute("SELECT artifact, receipt FROM handoffs WHERE grant_id = ?", (grant_id,))
        row = cursor.fetchone()
        if row is not None:
            self.backend.commit()
            return {"grant_id": grant_id, "replayed": True, "artifact": loads(row[0]), "receipt": loads(row[1])}
        receipt = {"schema": "odsp.coordinator-claim-receipt.v1", "artifact_digest": _digest(artifact)}
        self.backend.execute(
            "INSERT INTO handoffs (grant_id, artifact, receipt) VALUES (?, ?, ?)",
            (grant_id, _canonical(artifact).decode("ascii"), _canonical(receipt).decode("ascii")),
        )
        self._append({"step": "handoff", "grant_id": grant_id, "artifact_digest": receipt["artifact_digest"]})
        self._maybe_crash("before_handoff_commit", commit=False)
        self.backend.commit()
        return {"grant_id": grant_id, "replayed": False, "artifact": artifact, "receipt": receipt, "authorizes_execution": False}

    def checkpoint(self) -> dict[str, Any]:
        def rows(sql: str) -> list[tuple]:
            return [tuple(row) for row in self.backend.execute(sql).fetchall()]

        snapshot = {
            "schema": "odsp.coordinator-checkpoint.v1",
            "jobs": rows("SELECT idempotency_key, request_digest, operation, status, fencing_token, executions, body FROM jobs ORDER BY idempotency_key"),
            "chain": rows("SELECT seq, previous_hash, record_hash, payload FROM chain ORDER BY seq"),
            "outbox": rows("SELECT seq, subject, body FROM outbox ORDER BY seq"),
            "leases": rows("SELECT name, token, holder FROM leases ORDER BY name"),
            "handoffs": rows("SELECT grant_id, artifact, receipt FROM handoffs ORDER BY grant_id"),
        }
        snapshot["exclusives"] = rows("SELECT name, holder FROM exclusives ORDER BY name")
        snapshot["chain_head"] = self.verify_chain()
        snapshot["digest"] = checkpoint_digest(snapshot)
        self.receipt = {
            "schema": RECEIPT_SCHEMA,
            "digest": snapshot["digest"],
            "chain_head": snapshot["chain_head"],
        }
        self._write_receipt(self.receipt)
        return snapshot

    def _write_receipt(self, receipt: dict[str, Any]) -> None:
        """Write the caller-supplied receipt beside a SQLite file.

        The receipt is not a row in the coordinator database. ``restore`` does
        not read this file; the caller passes the receipt in. A backend with
        no filesystem path writes nothing. That is Postgres, and an in-memory
        SQLite database.
        """
        path = getattr(self.backend, "path", None)
        if not path or path == ":memory:":
            return
        target = Path(str(path) + ".receipt.json")
        temporary = Path(str(path) + ".receipt.json.tmp")
        temporary.write_text(json.dumps(receipt, sort_keys=True, separators=(",", ":")), encoding="utf-8")
        os.replace(temporary, target)

    def restore(self, snapshot: dict[str, Any], receipt: dict[str, Any]) -> None:
        """Replace this coordinator from a checkpoint only when the operator receipt matches.

        The receipt is supplied by the caller. It is not read back from disk.
        snapshot['digest'] is not authority. Validation of the receipt schema,
        the digest shape, and the chain finishes before the first write. The
        writes are one transaction and roll back together.
        """
        if snapshot.get("schema") != "odsp.coordinator-checkpoint.v1":
            raise ValueError("unknown checkpoint")
        if snapshot.get("exclusives") is None:
            raise ValueError("checkpoint is missing exclusives")
        for field in _CHECKPOINT_FIELDS:
            if field not in snapshot:
                raise ValueError("checkpoint is missing " + field)
        if not isinstance(receipt, dict) or receipt.get("schema") != RECEIPT_SCHEMA:
            raise ValueError("checkpoint receipt is not operator-held")
        trusted = receipt.get("digest")
        if not isinstance(trusted, str) or re.fullmatch(r"sha256:[0-9a-f]{64}", trusted) is None:
            raise ValueError("checkpoint receipt digest is missing")
        if checkpoint_digest(snapshot) != trusted:
            raise ValueError("checkpoint does not match the operator receipt")
        head = _chain_head_of(list(snapshot["chain"]))
        if head != snapshot.get("chain_head") or head != receipt.get("chain_head"):
            raise ValueError("restored chain head differs")
        self.backend.begin_immediate()
        try:
            for key, digest, operation, status, token, executions, body in snapshot["jobs"]:
                loads(body)
                self.backend.execute(
                    "INSERT INTO jobs (idempotency_key, request_digest, operation, status, fencing_token, executions, body) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (key, digest, operation, status, token, executions, body),
                )
            for seq, previous, record, payload in snapshot["chain"]:
                self.backend.execute(
                    "INSERT INTO chain (seq, previous_hash, record_hash, payload) VALUES (?, ?, ?, ?)",
                    (seq, previous, record, payload),
                )
            for seq, subject, body in snapshot["outbox"]:
                self.backend.execute("INSERT INTO outbox (seq, subject, body) VALUES (?, ?, ?)", (seq, subject, body))
            for name, token, holder in snapshot["leases"]:
                self.backend.execute("INSERT INTO leases (name, token, holder) VALUES (?, ?, ?)", (name, token, holder))
            for grant_id, artifact, claim_receipt in snapshot["handoffs"]:
                loads(artifact)
                loads(claim_receipt)
                self.backend.execute(
                    "INSERT INTO handoffs (grant_id, artifact, receipt) VALUES (?, ?, ?)",
                    (grant_id, artifact, claim_receipt),
                )
            for name, holder in snapshot["exclusives"]:
                self.backend.execute(
                    "INSERT INTO exclusives (name, holder) VALUES (?, ?)",
                    (name, holder),
                )
            if self.verify_chain() != head:
                raise ValueError("restored chain head differs")
            self.backend.commit()
        except Exception:
            self.backend.rollback()
            raise

    def resume(self, idempotency_key: str, operation: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Continue a job whose intent committed and whose receipt did not."""
        existing = self.read_job(idempotency_key)
        if existing is None:
            return self.submit(operation, arguments, idempotency_key)
        if existing.get("status") == "running" and "receipt" in existing:
            body = _canonical({"key": idempotency_key, "digest": existing["request_digest"]}).decode("ascii")
            self.backend.begin_immediate()
            cursor = self.backend.execute(
                "SELECT COUNT(*) FROM outbox WHERE subject = ? AND body = ?",
                ("coordinator.job", body),
            )
            if int(cursor.fetchone()[0]) == 0:
                self.backend.execute(
                    "INSERT INTO outbox (seq, subject, body) VALUES (?, ?, ?)",
                    (self._next_seq("outbox"), "coordinator.job", body),
                )
                self._append({"step": "outbox", "key": idempotency_key})
            self.backend.commit()
            replay = dict(existing)
            replay["replayed"] = True
            replay["authorizes_execution"] = False
            return replay
        if existing.get("status") != "intent":
            raise ValueError("job is not resumable")
        self.crash_at = None
        self.backend.begin_immediate()
        cursor = self.backend.execute(
            "SELECT status, fencing_token FROM jobs WHERE idempotency_key = ?",
            (idempotency_key,),
        )
        held = cursor.fetchone()
        if held is None or held[0] != "intent" or int(held[1]) != 0:
            self.backend.rollback()
            return _refused("fencing_token_mismatch")
        token = self._lease(idempotency_key)
        if token is None:
            return _refused("fencing_token_mismatch")
        artifact = {**existing, "status": "running", "fencing_token": token}
        receipt = {
            "schema": "odsp.coordinator-receipt.v1",
            "request_digest": existing["request_digest"],
            "fencing_token": token,
            "artifact_digest": _digest(artifact),
        }
        body = {"status": "running", "request_digest": existing["request_digest"], "artifact": artifact, "receipt": receipt}
        updated = self.backend.execute(
            "UPDATE jobs SET status = ?, fencing_token = ?, body = ? WHERE idempotency_key = ? AND status = ? AND fencing_token = ?",
            ("running", token, _canonical(body).decode("ascii"), idempotency_key, "intent", 0),
        )
        if updated.rowcount != 1:
            self.backend.rollback()
            return _refused("fencing_token_mismatch")
        self._append({"step": "publish", "key": idempotency_key, "artifact_digest": receipt["artifact_digest"]})
        self.backend.execute(
            "INSERT INTO outbox (seq, subject, body) VALUES (?, ?, ?)",
            (self._next_seq("outbox"), "coordinator.job", _canonical({"key": idempotency_key, "digest": existing["request_digest"]}).decode("ascii")),
        )
        self._append({"step": "outbox", "key": idempotency_key})
        self.backend.commit()
        return {**body, "replayed": False, "authorizes_execution": False}

    def hold_exclusive(self, name: str) -> dict[str, Any]:
        """Hold one named resource. A second holder is refused and does not run the job.

        Adapted from the pilot exclusive lease: the name is an identifier, the
        hold is durable, and a busy resource is exclusive_resource_busy. The
        hold does not authorize execution.
        """
        if not isinstance(name, str) or not name.isidentifier():
            raise ValueError("exclusive resource name is not usable")
        self.backend.begin_immediate()
        cursor = self.backend.execute("SELECT holder FROM exclusives WHERE name = ?", (name,))
        if cursor.fetchone() is not None:
            self.backend.rollback()
            return _refused("exclusive_resource_busy")
        try:
            self.backend.execute(
                "INSERT INTO exclusives (name, holder) VALUES (?, ?)",
                (name, "coordinator"),
            )
        except Exception as exc:
            if not _integrity(exc):
                raise
            self.backend.rollback()
            return _refused("exclusive_resource_busy")
        self._append({"step": "exclusive", "name": name})
        self.backend.commit()
        return {"name": name, "held": True, "holder": "coordinator", "authorizes_execution": False}

    def recover_lost(self, idempotency_key: str) -> dict[str, Any]:
        """Record a worker that died after intent and before a receipt.

        The pilot marks a running record whose lease is free as worker_lost and
        does not re-execute it. Published jobs here are already running and
        carry a receipt, so only an intent row is a lost worker. A finished job
        stays as published. This method does not call submit or resume.
        """
        self.backend.begin_immediate()
        cursor = self.backend.execute(
            "SELECT status, body FROM jobs WHERE idempotency_key = ?",
            (idempotency_key,),
        )
        row = cursor.fetchone()
        if row is None:
            self.backend.rollback()
            return _refused("unknown_job")
        status = row[0]
        body = loads(row[1])
        if status != "intent" or body is None or body.get("status") != "intent":
            self.backend.rollback()
            return _refused("not_a_lost_intent")
        failed = {
            "schema": "odsp.coordinator-intent.v1",
            "operation": body.get("operation"),
            "request_digest": body.get("request_digest"),
            "status": "failed",
            "error": "worker_lost",
            "executions": body.get("executions", 1),
            "authorizes_execution": False,
        }
        updated = self.backend.execute(
            "UPDATE jobs SET status = ?, body = ? WHERE idempotency_key = ? AND status = ?",
            ("failed", _canonical(failed).decode("ascii"), idempotency_key, "intent"),
        )
        if updated.rowcount != 1:
            self.backend.rollback()
            return _refused("not_a_lost_intent")
        self._append({"step": "worker_lost", "key": idempotency_key})
        self.backend.commit()
        return {**failed, "replayed": False}
