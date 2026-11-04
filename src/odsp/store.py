# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Content-addressed evidence blobs plus an append-only audit journal.

Blobs are written once. Admissions, runs, refusals, and reviews are journal
rows in SQLite and a mirrored JSONL file. Neither store trusts a caller-supplied
path: digests are hex identifiers, and the blob path is derived from that hex.
"""

from __future__ import annotations

import errno
import json
import os
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from odsp.audit_chain import GENESIS, AuditChainError, link_event, verify_lines
from odsp.canonical import canonical_bytes, sha256_digest
from odsp.isolation import INSTRUMENT_TIMEOUT_SECONDS, PROBE_TIMEOUT_SECONDS
from odsp.policy import Policy
from odsp.records import validate_observation
from odsp.refusals import (
    ATTEMPT_CONFLICT,
    ATTEMPT_LIMIT,
    DECISION_FORBIDDEN,
    DIGEST_MISMATCH,
    INVALID_ARGUMENT,
    MISSING_GRANT,
    NOT_FOUND,
    RECOVERY_HOLD,
    Refusal,
    STORE_BUSY,
    STORE_UNSAFE,
)
from odsp.stages import prepare_stage

_DIGEST = __import__("re").compile(r"^sha256:([0-9a-f]{64})$")
MAX_ATTEMPTS_PER_PLAN = 8
# The CPU rlimit does not bound wall time. A claim with no recorded owner is
# eligible for takeover only after twice the probe-plus-instrument ceiling,
# plus margin. A recorded live owner is never taken over, however old the claim.
CLAIM_TTL_SECONDS = 2 * (PROBE_TIMEOUT_SECONDS + INSTRUMENT_TIMEOUT_SECONDS) + 10


class JournalError(Exception):
    """The SQLite row and the JSONL line were not both durable."""


def is_sqlite_busy(exc: BaseException) -> bool:
    """True when the primary SQLite code is BUSY or LOCKED.

    Extended codes keep that primary code in the low byte, so
    SQLITE_BUSY_RECOVERY (261), SQLITE_BUSY_SNAPSHOT (517), and
    SQLITE_BUSY_TIMEOUT (773) count as busy.
    """
    code = getattr(exc, "sqlite_errorcode", None)
    if not isinstance(code, int):
        return False
    return (code & 0xFF) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _write_all(fd: int, payload: bytes) -> None:
    pending = payload
    while pending:
        count = os.write(fd, pending)
        if count <= 0:
            raise OSError("short write made no progress")
        pending = pending[count:]


def _claim_stamp() -> str:
    """Unique claim id. Second resolution would let a same-second takeover keep the old owner's finish key."""
    instant = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return instant + "." + secrets.token_hex(4)


def _parse_stamp(created_at: str) -> datetime:
    if len(created_at) >= 20 and created_at[19] == "Z":
        stamp = created_at[:20]
    elif len(created_at) >= 27 and created_at[19] == ".":
        stamp = created_at[:19] + "Z"
    else:
        raise ValueError(created_at)
    return datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _claim_expired(created_at: str) -> bool:
    return datetime.now(timezone.utc) - _parse_stamp(created_at) > timedelta(seconds=CLAIM_TTL_SECONDS)


def process_start(pid: int) -> str | None:
    """Boot-relative start time from /proc/<pid>/stat field 22, or None if gone."""
    try:
        raw = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    close = raw.rfind(")")
    if close < 0:
        return None
    fields = raw[close + 2 :].split()
    if len(fields) <= 19 or not fields[19].isdigit():
        return None
    return fields[19]


def _claim_detail() -> dict[str, Any]:
    pid = os.getpid()
    start = process_start(pid)
    detail: dict[str, Any] = {"phase": "claimed", "owner_pid": pid}
    if start is not None:
        detail["owner_start"] = start
    return detail


def _identity_known(detail: dict[str, Any]) -> bool:
    pid = detail.get("owner_pid")
    start = detail.get("owner_start")
    return (
        not isinstance(pid, bool)
        and isinstance(pid, int)
        and pid > 0
        and isinstance(start, str)
        and start.isdigit()
    )


def owner_alive(detail: dict[str, Any]) -> bool:
    if not _identity_known(detail):
        return False
    return process_start(detail["owner_pid"]) == detail["owner_start"]


def _reject_symlink_chain(path: Path) -> None:
    current = Path(path.anchor)
    parts = path.parts[1:]
    for part in parts:
        current = current / part
        if current.is_symlink():
            raise Refusal(STORE_UNSAFE, "A store path is a symlink.")


class Store:
    def __init__(self, root: Path) -> None:
        self.root = Path(os.path.abspath(root))
        _reject_symlink_chain(self.root)
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        for name in ("blobs", "receipts", "journal"):
            path = self.root / name
            if path.is_symlink():
                raise Refusal(STORE_UNSAFE, "A store directory is a symlink.")
            path.mkdir(exist_ok=True)
            os.chmod(path, 0o700)
        self._sweep_partial_blobs()
        self.jsonl_path = self.root / "journal" / "audit.jsonl"
        self.anchor_path = self.root / "journal" / "anchor.json"
        self.db_path = self.root / "journal" / "audit.sqlite"
        self._lock = threading.RLock()
        self._cv = threading.Condition(self._lock)
        # Autocommit. Multi-statement work starts an explicit transaction and
        # commits only after the JSONL append succeeds.
        self._db = sqlite3.connect(self.db_path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=5000")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._init_schema()

    def close(self) -> None:
        self._db.close()

    def _init_schema(self) -> None:
        self._db.executescript(
            """
            CREATE TABLE IF NOT EXISTS artifacts (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                digest TEXT NOT NULL UNIQUE,
                kind TEXT NOT NULL,
                schema TEXT NOT NULL,
                capture_type TEXT,
                bound_principal TEXT,
                retained_by TEXT NOT NULL,
                retained_at TEXT NOT NULL,
                byte_count INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS plans (
                digest TEXT PRIMARY KEY,
                principal_id TEXT NOT NULL,
                instrument_id TEXT NOT NULL,
                body TEXT NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS admissions (
                plan_digest TEXT PRIMARY KEY,
                admitted_by TEXT NOT NULL,
                admitted_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runs (
                attempt_key TEXT PRIMARY KEY,
                plan_digest TEXT NOT NULL,
                principal_id TEXT NOT NULL,
                status TEXT NOT NULL,
                result_digest TEXT,
                detail TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reviews (
                review_id TEXT PRIMARY KEY,
                principal_id TEXT NOT NULL,
                subject_digest TEXT NOT NULL,
                note TEXT NOT NULL,
                status TEXT NOT NULL,
                outcome_note TEXT,
                created_at TEXT NOT NULL,
                resolved_at TEXT
            );
            CREATE TABLE IF NOT EXISTS stages (
                identity TEXT PRIMARY KEY,
                stage TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                grant_name TEXT NOT NULL,
                actor TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS releases (
                digest TEXT PRIMARY KEY,
                scope TEXT NOT NULL,
                manifest TEXT NOT NULL,
                sealed_by TEXT NOT NULL,
                sealed_at TEXT NOT NULL,
                predecessor TEXT
            );
            CREATE TABLE IF NOT EXISTS release_grades (
                digest TEXT NOT NULL,
                grade TEXT NOT NULL,
                principal_id TEXT NOT NULL,
                evidence_digest TEXT,
                recorded_at TEXT NOT NULL,
                UNIQUE (digest, grade)
            );
            CREATE TABLE IF NOT EXISTS release_activation (
                scope TEXT PRIMARY KEY,
                digest TEXT NOT NULL,
                minimum_grade TEXT NOT NULL,
                activated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS release_closed (
                digest TEXT PRIMARY KEY,
                status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS release_retrievals (
                principal_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                digest TEXT NOT NULL,
                retrieved_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS release_sessions (
                session_id TEXT PRIMARY KEY,
                principal_id TEXT NOT NULL,
                digest TEXT NOT NULL,
                release_id TEXT NOT NULL,
                grade TEXT NOT NULL,
                activated_at TEXT NOT NULL,
                status TEXT NOT NULL,
                successor TEXT
            );
            CREATE TABLE IF NOT EXISTS release_joins (
                left_digest TEXT NOT NULL,
                right_digest TEXT NOT NULL,
                evidence TEXT NOT NULL,
                actor TEXT NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (left_digest, right_digest)
            );
            CREATE TABLE IF NOT EXISTS release_notices (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                principal_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                digest TEXT NOT NULL,
                successor TEXT,
                kind TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS audit (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                principal_id TEXT NOT NULL,
                kind TEXT NOT NULL,
                tool TEXT,
                code TEXT,
                subject_digest TEXT,
                detail TEXT NOT NULL
            );
            """
        )
        self._db.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS release_grades_digest_grade ON release_grades (digest, grade)"
        )
        self._db.commit()

    def blob_path(self, digest: str) -> Path:
        hex_id = self.hex_digest(digest)
        return self.root / "blobs" / hex_id[:2] / hex_id[2:]

    def receipt_path(self, digest: str) -> Path:
        return self.root / "receipts" / (self.hex_digest(digest) + ".json")

    @staticmethod
    def hex_digest(digest: str) -> str:
        match = _DIGEST.fullmatch(digest)
        if not match:
            raise Refusal(NOT_FOUND, "No artifact is stored under that id.")
        return match.group(1)

    def retain_stage(
        self,
        stage: str,
        entity_id: str,
        body: dict[str, Any],
        *,
        actor: str,
        grants: frozenset[str] | set[str],
        policy: Policy | None = None,
        cited_results: list[str] | None = None,
        cited_verifications: list[str] | None = None,
    ) -> dict[str, Any]:
        effective = grants
        if stage == "decision":
            if not isinstance(policy, Policy) or actor != policy.principal_id or not policy.has("operator.decision"):
                raise Refusal(DECISION_FORBIDDEN, "A decision is written by a loaded operator policy.")
            effective = policy.grants
        prepared = prepare_stage(
            stage,
            entity_id,
            body,
            actor=actor,
            grants=effective,
            cited_results=cited_results,
            cited_verifications=cited_verifications,
        )
        if prepared["grant"] not in effective:
            raise Refusal(MISSING_GRANT, "The authenticated principal does not hold that stage grant.")
        if stage == "decision":
            for digest in [*prepared["cited_results"], *prepared["cited_verifications"]]:
                row = self._db.execute("SELECT stage FROM stages WHERE identity = ?", (digest,)).fetchone()
                expected = "result" if digest in prepared["cited_results"] else "verification"
                if row is None or row["stage"] != expected:
                    raise Refusal(INVALID_ARGUMENT, "A decision citation is not a retained result or verification.")
        identity = prepared["identity"]
        raw = prepared.pop("bytes")
        self.audit(
            principal_id=actor,
            kind="stage",
            tool=prepared["grant"],
            code=None,
            subject_digest=identity,
            detail={"stage": stage, "entity_id": entity_id, "phase": "before_retain"},
        )
        self._publish_blob(self.hex_digest(identity), raw)
        created_at = _now()
        with self._lock:
            existing = self._db.execute("SELECT identity FROM stages WHERE identity = ?", (identity,)).fetchone()
            if existing is None:
                self._db.execute(
                    "INSERT INTO stages (identity, stage, entity_id, grant_name, actor, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (identity, stage, entity_id, prepared["grant"], actor, created_at),
                )
                self._db.commit()
        return {"identity": identity, "stage": stage, "grant": prepared["grant"], "entity_id": entity_id}

    def retain_observation(self, payload: Any, *, operator_id: str) -> dict[str, Any]:
        cleaned = validate_observation(payload)
        body = canonical_bytes(cleaned)
        digest = sha256_digest(body)
        return self._retain_blob(
            digest=digest,
            body=body,
            kind="observation",
            schema=cleaned["schema"],
            capture_type=cleaned["capture_type"],
            bound_principal=None,
            retained_by=operator_id,
        )

    def retain_result(self, result: dict[str, Any], *, principal_id: str) -> dict[str, Any]:
        body = canonical_bytes(result)
        digest = sha256_digest(body)
        return self._retain_blob(
            digest=digest,
            body=body,
            kind="result",
            schema=str(result["schema"]),
            capture_type=None,
            bound_principal=principal_id,
            retained_by=principal_id,
        )

    def _retain_blob(
        self,
        *,
        digest: str,
        body: bytes,
        kind: str,
        schema: str,
        capture_type: str | None,
        bound_principal: str | None,
        retained_by: str,
        audit_principal: str | None = None,
    ) -> dict[str, Any]:
        self._publish_blob(self.hex_digest(digest), body)
        retained_at = _now()
        receipt = {
            "schema": "odsp.receipt.v1",
            "payload_digest": digest,
            "kind": kind,
            "retained_by": retained_by,
            "retained_at": retained_at,
        }

        receipt_touched = False
        prior_receipt: bytes | None = None

        def restore_receipt() -> None:
            if not receipt_touched:
                return
            path = self.receipt_path(digest)
            if prior_receipt is None:
                path.unlink(missing_ok=True)
                self._sync_directory(path.parent)
            else:
                self._replace_receipt_bytes(path, prior_receipt)

        def change() -> dict[str, Any]:
            nonlocal receipt_touched, prior_receipt
            row = self._db.execute(
                "SELECT digest, retained_at, retained_by, kind FROM artifacts WHERE digest = ?",
                (digest,),
            ).fetchone()
            stored = dict(receipt)
            if row is None:
                self._db.execute(
                    """
                    INSERT INTO artifacts (digest, kind, schema, capture_type, bound_principal, retained_by, retained_at, byte_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (digest, kind, schema, capture_type, bound_principal, retained_by, retained_at, len(body)),
                )
                path = self.receipt_path(digest)
                if path.is_symlink():
                    raise Refusal(STORE_UNSAFE, "A stored receipt is a symlink.")
                prior_receipt = path.read_bytes() if path.exists() else None
                receipt_touched = True
                self._write_receipt(digest, stored)
            else:
                stored["retained_at"] = row["retained_at"]
                stored["retained_by"] = row["retained_by"]
                stored["kind"] = row["kind"]
            return {"digest": digest, "kind": kind, "receipt": stored}

        if audit_principal is None:
            with self._lock:
                self._db.execute("BEGIN IMMEDIATE")
                try:
                    result = change()
                    self._db.commit()
                except Exception:
                    try:
                        restore_receipt()
                    finally:
                        self._db.rollback()
                    raise
            return result
        return self._commit_with_audit(
            change,
            principal_id=audit_principal,
            kind="retain",
            tool="operator.retain",
            code=None,
            subject_digest=digest,
            detail_of=lambda _receipt: {"kind": kind, "phase": "before_retain"},
            on_rollback=restore_receipt,
        )

    def _write_receipt(self, digest: str, receipt: dict[str, Any]) -> None:
        # Called only for a newly inserted artifact under the writer lock. A
        # receipt left by an interrupted old retain is not authoritative.
        self._replace_receipt_bytes(self.receipt_path(digest), canonical_bytes(receipt))

    def _replace_receipt_bytes(self, path: Path, data: bytes) -> None:
        temporary = path.with_name(path.name + "." + secrets.token_hex(8) + ".partial")
        try:
            fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o444)
            try:
                _write_all(fd, data)
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(temporary, path)
            self._sync_directory(path.parent)
        finally:
            temporary.unlink(missing_ok=True)

    def read_blob(self, digest: str) -> bytes:
        path = self.blob_path(digest)
        if path.is_symlink():
            raise Refusal(STORE_UNSAFE, "A stored blob is a symlink.")
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        except OSError as exc:
            raise Refusal(NOT_FOUND, "No artifact is stored under that id.") from exc
        try:
            chunks: list[bytes] = []
            while True:
                block = os.read(fd, 1024 * 1024)
                if not block:
                    break
                chunks.append(block)
        finally:
            os.close(fd)
        return b"".join(chunks)

    def read_receipt(self, digest: str) -> dict[str, Any]:
        path = self.receipt_path(digest)
        if not path.is_file():
            raise Refusal(DIGEST_MISMATCH, "Receipt is missing for a stored digest.")
        receipt = json.loads(path.read_text(encoding="utf-8"))
        if receipt.get("payload_digest") != digest:
            raise Refusal(DIGEST_MISMATCH, "Receipt digest does not match the content address.")
        return receipt

    def artifact_row(self, digest: str) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute("SELECT * FROM artifacts WHERE digest = ?", (digest,)).fetchone()

    def list_visible(self, principal_id: str, *, kind: str | None, limit: int, offset: int) -> list[dict[str, Any]]:
        with self._lock:
            return self._list_visible(principal_id, kind=kind, limit=limit, offset=offset)

    def _list_visible(self, principal_id: str, *, kind: str | None, limit: int, offset: int) -> list[dict[str, Any]]:
        if kind is None:
            rows = self._db.execute(
                """
                SELECT digest, kind, schema, capture_type, retained_at
                FROM artifacts
                WHERE kind = 'observation' OR bound_principal = ?
                ORDER BY seq
                LIMIT ? OFFSET ?
                """,
                (principal_id, limit, offset),
            ).fetchall()
        else:
            rows = self._db.execute(
                """
                SELECT digest, kind, schema, capture_type, retained_at
                FROM artifacts
                WHERE (kind = 'observation' OR bound_principal = ?) AND kind = ?
                ORDER BY seq
                LIMIT ? OFFSET ?
                """,
                (principal_id, kind, limit, offset),
            ).fetchall()
        return [dict(row) for row in rows]

    def visible(self, principal_id: str, digest: str) -> sqlite3.Row:
        row = self.artifact_row(digest)
        if row is None:
            raise Refusal(NOT_FOUND, "No artifact is stored under that id.")
        if row["kind"] != "observation" and row["bound_principal"] != principal_id:
            raise Refusal(NOT_FOUND, "No artifact is stored under that id.")
        return row

    def put_plan(self, *, digest: str, principal_id: str, instrument_id: str, body: dict[str, Any]) -> dict[str, Any]:
        encoded = canonical_bytes(body).decode("ascii")
        with self._lock:
            existing = self._db.execute("SELECT status, created_at FROM plans WHERE digest = ?", (digest,)).fetchone()
            if existing is None:
                created_at = _now()
                self._db.execute(
                    "INSERT INTO plans (digest, principal_id, instrument_id, body, status, created_at) VALUES (?, ?, ?, ?, 'proposed', ?)",
                    (digest, principal_id, instrument_id, encoded, created_at),
                )
                self._db.commit()
                status = "proposed"
            else:
                status = existing["status"]
                created_at = existing["created_at"]
        return {"plan_id": digest, "digest": digest, "status": status, "created_at": created_at}

    def get_plan(self, digest: str) -> sqlite3.Row:
        with self._lock:
            row = self._db.execute("SELECT * FROM plans WHERE digest = ?", (digest,)).fetchone()
        if row is None:
            raise Refusal(NOT_FOUND, "No plan is stored under that digest.")
        return row

    def admit_plan(self, digest: str, *, admitted_by: str) -> dict[str, Any]:
        with self._lock:
            plan = self.get_plan(digest)
            existing = self._db.execute("SELECT * FROM admissions WHERE plan_digest = ?", (digest,)).fetchone()
            if existing is None:
                admitted_at = _now()
                self._db.execute(
                    "INSERT INTO admissions (plan_digest, admitted_by, admitted_at) VALUES (?, ?, ?)",
                    (digest, admitted_by, admitted_at),
                )
                self._db.execute("UPDATE plans SET status = 'admitted' WHERE digest = ?", (digest,))
                self._db.commit()
                replay = False
            else:
                admitted_at = existing["admitted_at"]
                admitted_by = existing["admitted_by"]
                replay = True
        return {
            "plan_id": digest,
            "digest": digest,
            "status": "admitted",
            "admitted_by": admitted_by,
            "admitted_at": admitted_at,
            "replay": replay,
            "principal_id": plan["principal_id"],
            "instrument_id": plan["instrument_id"],
        }

    def is_admitted(self, digest: str) -> bool:
        with self._lock:
            row = self._db.execute("SELECT plan_digest FROM admissions WHERE plan_digest = ?", (digest,)).fetchone()
        return row is not None

    def get_run(self, attempt_key: str) -> sqlite3.Row | None:
        with self._lock:
            return self._db.execute("SELECT * FROM runs WHERE attempt_key = ?", (attempt_key,)).fetchone()

    def claim_run(self, *, attempt_key: str, plan_digest: str, principal_id: str) -> tuple[str, str | None]:
        """Claim an attempt before any instrument spawn.

        Returns ("execute", created_at) for the single owner, ("replay", None)
        when that attempt already finished, or ("wait", None) when another
        caller owns a live claim. IntegrityError from a lost insert is a wait
        or a replay, never a second execution. A plan may have at most
        MAX_ATTEMPTS_PER_PLAN distinct attempt keys.         A claim whose recorded
        owner is still alive is never taken over. A dead owner is held. A claim
        with no owner identity waits until CLAIM_TTL_SECONDS and is then held.
        It is never taken over.
        """
        now = _claim_stamp()
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                try:
                    row = self._db.execute("SELECT * FROM runs WHERE attempt_key = ?", (attempt_key,)).fetchone()
                except sqlite3.IntegrityError:
                    self._db.rollback()
                    return self._conflict_result(attempt_key, plan_digest, principal_id)
                if row is None:
                    count = self._db.execute(
                        "SELECT COUNT(*) AS n FROM runs WHERE plan_digest = ?",
                        (plan_digest,),
                    ).fetchone()["n"]
                    if count >= MAX_ATTEMPTS_PER_PLAN:
                        self._db.rollback()
                        raise Refusal(ATTEMPT_LIMIT, "That plan has used its attempt limit.")
                    try:
                        self._db.execute(
                            """
                            INSERT INTO runs (attempt_key, plan_digest, principal_id, status, result_digest, detail, created_at)
                            VALUES (?, ?, ?, 'claimed', NULL, ?, ?)
                            """,
                            (attempt_key, plan_digest, principal_id, canonical_bytes(_claim_detail()).decode("ascii"), now),
                        )
                    except sqlite3.IntegrityError:
                        self._db.rollback()
                        return self._conflict_result(attempt_key, plan_digest, principal_id)
                    self._db.commit()
                    return ("execute", now)
                if row["principal_id"] != principal_id or row["plan_digest"] != plan_digest:
                    self._db.rollback()
                    raise Refusal(ATTEMPT_CONFLICT, "attempt_key is already bound to a different run.")
                if row["status"] in {"succeeded", "failed"}:
                    self._db.rollback()
                    return ("replay", None)
                if row["status"] == "recovery_hold":
                    self._db.rollback()
                    raise Refusal(RECOVERY_HOLD, "That run is held for operator recovery.")
                try:
                    detail = json.loads(row["detail"])
                except json.JSONDecodeError:
                    detail = {}
                if not isinstance(detail, dict):
                    detail = {}
                if owner_alive(detail):
                    self._db.rollback()
                    return ("wait", None)
                if not _identity_known(detail) and not _claim_expired(row["created_at"]):
                    self._db.rollback()
                    return ("wait", None)
                self._db.execute(
                    "UPDATE runs SET status = 'recovery_hold' WHERE attempt_key = ? AND status = 'claimed'",
                    (attempt_key,),
                )
                self._db.commit()
                if _identity_known(detail):
                    raise Refusal(RECOVERY_HOLD, "The previous owner is gone. The run is held for the operator.")
                raise Refusal(RECOVERY_HOLD, "The claim has no owner identity. The run is held for the operator.")
            except Refusal:
                raise
            except sqlite3.IntegrityError:
                self._db.rollback()
                return self._conflict_result(attempt_key, plan_digest, principal_id)
            except Exception:
                self._db.rollback()
                raise

    def _conflict_result(self, attempt_key: str, plan_digest: str, principal_id: str) -> tuple[str, str | None]:
        row = self._db.execute("SELECT * FROM runs WHERE attempt_key = ?", (attempt_key,)).fetchone()
        if row is None:
            return ("wait", None)
        if row["principal_id"] != principal_id or row["plan_digest"] != plan_digest:
            raise Refusal(ATTEMPT_CONFLICT, "attempt_key is already bound to a different run.")
        if row["status"] in {"succeeded", "failed"}:
            return ("replay", None)
        return ("wait", None)

    def finish_run(
        self,
        *,
        attempt_key: str,
        created_at: str,
        status: str,
        result_digest: str | None,
        detail: dict[str, Any],
    ) -> bool:
        with self._cv:
            cursor = self._db.execute(
                """
                UPDATE runs
                SET status = ?, result_digest = ?, detail = ?
                WHERE attempt_key = ? AND status = 'claimed' AND created_at = ?
                """,
                (status, result_digest, canonical_bytes(detail).decode("ascii"), attempt_key, created_at),
            )
            self._cv.notify_all()
            return cursor.rowcount == 1

    def release_run(self, *, attempt_key: str, created_at: str) -> None:
        with self._cv:
            self._db.execute(
                "DELETE FROM runs WHERE attempt_key = ? AND status = 'claimed' AND created_at = ?",
                (attempt_key, created_at),
            )
            self._cv.notify_all()

    def wait_run(self, timeout: float) -> None:
        with self._cv:
            self._cv.wait(timeout=timeout)

    def list_reviews(self) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT review_id, status, subject_digest FROM reviews ORDER BY review_id"
        ).fetchall()
        return [
            {"review_id": row["review_id"], "status": row["status"], "subject_digest": row["subject_digest"]}
            for row in rows
        ]

    def list_stages(self) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT identity, stage, entity_id, grant_name, actor, created_at FROM stages ORDER BY created_at, identity"
        ).fetchall()
        return [dict(row) for row in rows]

    def put_review(self, *, review_id: str, principal_id: str, subject_digest: str, note: str) -> dict[str, Any]:
        created_at = _now()
        with self._lock:
            self._db.execute(
                """
                INSERT INTO reviews (review_id, principal_id, subject_digest, note, status, created_at)
                VALUES (?, ?, ?, ?, 'pending', ?)
                """,
                (review_id, principal_id, subject_digest, note, created_at),
            )
            self._db.commit()
        return {
            "review_id": review_id,
            "status": "pending",
            "subject_digest": subject_digest,
            "held": True,
            "model_writable": False,
            "created_at": created_at,
        }

    def review_owner(self, review_id: str) -> str:
        row = self._db.execute("SELECT principal_id FROM reviews WHERE review_id = ?", (review_id,)).fetchone()
        if row is None:
            raise Refusal(NOT_FOUND, "No review is stored under that id.")
        return str(row["principal_id"])

    def get_review(self, review_id: str, principal_id: str) -> dict[str, Any]:
        row = self._db.execute("SELECT * FROM reviews WHERE review_id = ?", (review_id,)).fetchone()
        if row is None or row["principal_id"] != principal_id:
            raise Refusal(NOT_FOUND, "No review is stored under that id.")
        return {
            "review_id": row["review_id"],
            "status": row["status"],
            "subject_digest": row["subject_digest"],
            "held": True,
            "model_writable": False,
            "outcome_note": row["outcome_note"],
            "created_at": row["created_at"],
            "resolved_at": row["resolved_at"],
        }

    def resolve_review(self, review_id: str, *, outcome: str, note: str) -> dict[str, Any]:
        if outcome not in {"accepted", "rejected"}:
            raise Refusal(INVALID_ARGUMENT, "Review outcome is not accepted or rejected.")
        with self._lock:
            row = self._db.execute("SELECT * FROM reviews WHERE review_id = ?", (review_id,)).fetchone()
            if row is None:
                raise Refusal(NOT_FOUND, "No review is stored under that id.")
            if row["status"] != "pending":
                return self._review_dict(row)
            resolved_at = _now()
            self._db.execute(
                "UPDATE reviews SET status = ?, outcome_note = ?, resolved_at = ? WHERE review_id = ?",
                (outcome, note, resolved_at, review_id),
            )
            self._db.commit()
            row = self._db.execute("SELECT * FROM reviews WHERE review_id = ?", (review_id,)).fetchone()
        return self._review_dict(row)

    @staticmethod
    def _review_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "review_id": row["review_id"],
            "status": row["status"],
            "subject_digest": row["subject_digest"],
            "principal_id": row["principal_id"],
            "held": True,
            "model_writable": False,
            "outcome_note": row["outcome_note"],
            "resolved_at": row["resolved_at"],
        }

    def _commit_with_audit(
        self,
        change: Any,
        *,
        principal_id: str,
        kind: str,
        tool: str | None,
        code: str | None,
        subject_digest: str | None,
        detail_of: Any,
        on_rollback: Any = None,
    ) -> Any:
        """Run a state change and its audit event in one transaction.

        The state change is not committed if the journal write fails, and the
        audit row is not committed if the state change fails.
        """
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            offset: int | None = None
            prior_anchor: bytes | None = None
            started_audit = False
            journal_existed = False
            try:
                journal_existed = self.jsonl_path.exists()
                prior_anchor = self._anchor_bytes()
                offset = self.jsonl_path.stat().st_size if journal_existed else 0
                result = change()
                started_audit = True
                self._record_audit(
                    principal_id=principal_id,
                    kind=kind,
                    tool=tool,
                    code=code,
                    subject_digest=subject_digest,
                    detail=detail_of(result),
                )
                self._commit_audit()
                return result
            except Exception as exc:
                try:
                    try:
                        if offset is not None:
                            self._restore_journal(offset, prior_anchor, journal_existed)
                    finally:
                        if on_rollback is not None:
                            on_rollback()
                finally:
                    self._db.rollback()
                if is_sqlite_busy(exc):
                    raise
                if started_audit:
                    raise JournalError("audit journal write failed") from exc
                raise

    def run_immediate(self, change: Any, audit_of: Any = None) -> Any:
        """One transaction. An audit row is written only when audit_of returns one."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            offset: int | None = None
            prior_anchor: bytes | None = None
            started_audit = False
            journal_existed = False
            try:
                journal_existed = self.jsonl_path.exists()
                prior_anchor = self._anchor_bytes()
                offset = self.jsonl_path.stat().st_size if journal_existed else 0
                result = change()
                audit = audit_of(result) if audit_of is not None else None
                if audit is not None:
                    started_audit = True
                    self._record_audit(**audit)
                self._commit_audit()
                return result
            except Exception as exc:
                try:
                    if offset is not None:
                        self._restore_journal(offset, prior_anchor, journal_existed)
                finally:
                    self._db.rollback()
                if is_sqlite_busy(exc):
                    raise
                if started_audit:
                    raise JournalError("audit journal write failed") from exc
                raise

    def audit(
        self,
        *,
        principal_id: str,
        kind: str,
        tool: str | None,
        code: str | None,
        subject_digest: str | None,
        detail: dict[str, Any],
    ) -> None:
        try:
            self._commit_with_audit(
                lambda: None, principal_id=principal_id, kind=kind, tool=tool,
                code=code, subject_digest=subject_digest, detail_of=lambda _: detail,
            )
        except JournalError:
            raise
        except Exception as exc:
            if is_sqlite_busy(exc):
                raise Refusal(STORE_BUSY, "The store is busy. Retry the request.", final=False) from exc
            raise JournalError("audit journal write failed") from exc

    def _restore_journal(self, offset: int, prior_anchor: bytes | None, existed: bool) -> None:
        """Compensate every append while still holding the database writer lock."""
        try:
            if existed:
                self._truncate_jsonl(offset)
            elif self.jsonl_path.exists():
                self.jsonl_path.unlink()
                self._sync_directory(self.jsonl_path.parent)
        finally:
            self._restore_anchor(prior_anchor)
            self._sync_directory(self.anchor_path.parent)

    @staticmethod
    def _sync_directory(path: Path) -> None:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _record_audit(
        self,
        *,
        principal_id: str,
        kind: str,
        tool: str | None,
        code: str | None,
        subject_digest: str | None,
        detail: dict[str, Any],
    ) -> tuple[int, bytes | None]:
        """Append one audit row. The caller owns the open transaction."""
        encoded = canonical_bytes(detail).decode("ascii")
        ts = _now()
        cursor = self._db.execute(
            """
            INSERT INTO audit (ts, principal_id, kind, tool, code, subject_digest, detail)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (ts, principal_id, kind, tool, code, subject_digest, encoded),
        )
        seq = cursor.lastrowid
        previous = self._head_hash()
        event = link_event(
            {
                "seq": seq,
                "ts": ts,
                "principal_id": principal_id,
                "kind": kind,
                "tool": tool,
                "code": code,
                "subject_digest": subject_digest,
                "detail": detail,
            },
            previous,
        )
        prior_anchor = self._anchor_bytes()
        offset = self._append_jsonl(event)
        self._write_anchor(event["record_hash"], int(seq))
        return offset, prior_anchor

    def _commit_audit(self) -> None:
        self._db.commit()

    def _append_jsonl(self, event: dict[str, Any]) -> int:
        line = canonical_bytes(event) + b"\n"
        fd = os.open(self.jsonl_path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o644)
        start = 0
        try:
            start = os.lseek(fd, 0, os.SEEK_END)
            written = 0
            while written < len(line):
                count = os.write(fd, line[written:])
                if count <= 0:
                    os.ftruncate(fd, start)
                    raise OSError("short audit write")
                written += count
            os.fsync(fd)
            return start
        except Exception:
            try:
                os.ftruncate(fd, start)
                os.fsync(fd)
            except OSError:
                pass
            raise
        finally:
            os.close(fd)

    def _truncate_jsonl(self, offset: int) -> None:
        fd = os.open(self.jsonl_path, os.O_RDWR)
        try:
            os.ftruncate(fd, offset)
            os.fsync(fd)
        finally:
            os.close(fd)

    def journal_consistent(self) -> bool:
        rows = self._db.execute("SELECT seq FROM audit ORDER BY seq").fetchall()
        if not self.jsonl_path.exists():
            return len(rows) == 0
        text = self.jsonl_path.read_text(encoding="utf-8")
        lines = [line for line in text.splitlines() if line.strip()]
        if len(lines) != len(rows):
            return False
        for row, line in zip(rows, lines):
            event = json.loads(line)
            if event.get("seq") != row["seq"]:
                return False
        try:
            head = verify_lines(lines)
        except (AuditChainError, json.JSONDecodeError, KeyError):
            return False
        return head == self._head_hash()

    def _head_hash(self) -> str:
        if not self.anchor_path.is_file():
            return GENESIS
        payload = json.loads(self.anchor_path.read_text(encoding="utf-8"))
        head = payload.get("head_hash")
        if not isinstance(head, str):
            return GENESIS
        return head

    def _anchor_bytes(self) -> bytes | None:
        if not self.anchor_path.is_file():
            return None
        return self.anchor_path.read_bytes()

    def _write_anchor(self, head_hash: str, sequence: int) -> None:
        body = canonical_bytes({"schema": "odsp.audit-anchor.v1", "head_hash": head_hash, "sequence": sequence})
        fd = os.open(self.anchor_path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_NOFOLLOW, 0o644)
        try:
            pending = body
            while pending:
                count = os.write(fd, pending)
                if count <= 0:
                    raise OSError("anchor write made no progress")
                pending = pending[count:]
            os.fsync(fd)
        finally:
            os.close(fd)

    def _restore_anchor(self, prior: bytes | None) -> None:
        if prior is None:
            if self.anchor_path.is_file():
                self.anchor_path.unlink()
            return
        fd = os.open(self.anchor_path, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | os.O_NOFOLLOW, 0o644)
        try:
            _write_all(fd, prior)
            os.fsync(fd)
        finally:
            os.close(fd)

    def _publish_blob(self, hex_id: str, body: bytes) -> None:
        """Publish through directory fds opened with O_DIRECTORY|O_NOFOLLOW.

        A blobs/ symlink swapped in after startup fails this open instead of
        being followed.
        """
        root_fd = self._open_dir(None, os.fspath(self.root))
        try:
            blobs_fd = self._open_dir(root_fd, "blobs")
            try:
                shard_fd = self._open_or_mkdir(blobs_fd, hex_id[:2])
                try:
                    self._place_blob(shard_fd, hex_id[2:], body)
                    os.fsync(shard_fd)
                finally:
                    os.close(shard_fd)
                os.fsync(blobs_fd)
            finally:
                os.close(blobs_fd)
        finally:
            os.close(root_fd)

    def _open_dir(self, dir_fd: int | None, name: str) -> int:
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        try:
            if dir_fd is None:
                return os.open(name, flags)
            return os.open(name, flags, dir_fd=dir_fd)
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise Refusal(STORE_UNSAFE, "A store path is a symlink.") from exc
            raise

    def _open_or_mkdir(self, parent: int, name: str) -> int:
        try:
            fd = self._open_dir(parent, name)
        except FileNotFoundError:
            fd = None
        if fd is None:
            try:
                os.mkdir(name, 0o700, dir_fd=parent)
            except FileExistsError:
                pass
            fd = self._open_dir(parent, name)
        os.fchmod(fd, 0o700)
        return fd

    def _place_blob(self, dir_fd: int, name: str, body: bytes) -> None:
        existing = self._read_at(dir_fd, name)
        if existing is not None:
            if existing != body:
                raise Refusal(DIGEST_MISMATCH, "Content address already stores different bytes.")
            return
        tmp = f".{name}.{secrets.token_hex(8)}.tmp"
        flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW
        fd = os.open(tmp, flags, 0o644, dir_fd=dir_fd)
        try:
            written = 0
            while written < len(body):
                count = os.write(fd, body[written:])
                if count <= 0:
                    raise OSError("short blob write")
                written += count
            os.fchmod(fd, 0o444)
            os.fsync(fd)
        except Exception:
            os.close(fd)
            os.unlink(tmp, dir_fd=dir_fd)
            raise
        os.close(fd)
        try:
            os.link(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        except FileExistsError:
            os.unlink(tmp, dir_fd=dir_fd)
            existing = self._read_at(dir_fd, name)
            if existing != body:
                raise Refusal(DIGEST_MISMATCH, "Content address already stores different bytes.")
            return
        except Exception:
            try:
                os.unlink(tmp, dir_fd=dir_fd)
            except FileNotFoundError:
                pass
            raise
        os.unlink(tmp, dir_fd=dir_fd)

    def _read_at(self, dir_fd: int, name: str) -> bytes | None:
        try:
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=dir_fd)
        except FileNotFoundError:
            return None
        except OSError as exc:
            if exc.errno in (errno.ELOOP, errno.ENOTDIR):
                raise Refusal(STORE_UNSAFE, "A store path is a symlink.") from exc
            raise
        try:
            chunks: list[bytes] = []
            while True:
                block = os.read(fd, 1024 * 1024)
                if not block:
                    break
                chunks.append(block)
            return b"".join(chunks)
        finally:
            os.close(fd)

    def _sweep_partial_blobs(self) -> None:
        blobs = self.root / "blobs"
        if not blobs.is_dir() or blobs.is_symlink():
            return
        for tmp in blobs.rglob("*.tmp"):
            if tmp.is_symlink() or not tmp.is_file():
                continue
            tmp.unlink()

    def hold_for_recovery(self, attempt_key: str, *, actor: str) -> dict[str, Any]:
        """Freeze a claimed run. The audit is written before the status change."""
        with self._lock:
            row = self._db.execute("SELECT status FROM runs WHERE attempt_key = ?", (attempt_key,)).fetchone()
            if row is None:
                raise Refusal(NOT_FOUND, "No run is stored under that attempt key.")
            if row["status"] != "claimed":
                raise Refusal(RECOVERY_HOLD, "Only a claimed run can be held for recovery.")
            self.audit(
                principal_id=actor,
                kind="run",
                tool="operator.recover",
                code=RECOVERY_HOLD,
                subject_digest=None,
                detail={"attempt_key": attempt_key, "phase": "before_hold"},
            )
            self._db.execute(
                "UPDATE runs SET status = 'recovery_hold' WHERE attempt_key = ? AND status = 'claimed'",
                (attempt_key,),
            )
            self._db.commit()
        return {"attempt_key": attempt_key, "status": "recovery_hold", "owner": actor}

    def release_recovery(self, attempt_key: str, *, actor: str) -> dict[str, Any]:
        """Hand a held run back to an authenticated operator. Does not execute it."""
        with self._lock:
            row = self._db.execute("SELECT status FROM runs WHERE attempt_key = ?", (attempt_key,)).fetchone()
            if row is None:
                raise Refusal(NOT_FOUND, "No run is stored under that attempt key.")
            if row["status"] != "recovery_hold":
                raise Refusal(RECOVERY_HOLD, "Only a held run can be released.")
            stamp = _claim_stamp()
            self.audit(
                principal_id=actor,
                kind="run",
                tool="operator.recover",
                code=None,
                subject_digest=None,
                detail={"attempt_key": attempt_key, "phase": "before_release"},
            )
            self._db.execute(
                "UPDATE runs SET status = 'claimed', created_at = ?, detail = ?, principal_id = ? WHERE attempt_key = ? AND status = 'recovery_hold'",
                (stamp, canonical_bytes(_claim_detail()).decode("ascii"), actor, attempt_key),
            )
            self._db.commit()
        return {"attempt_key": attempt_key, "status": "claimed", "owner": actor}

    def abandon_recovery(self, attempt_key: str, *, actor: str) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute("SELECT status FROM runs WHERE attempt_key = ?", (attempt_key,)).fetchone()
            if row is None:
                raise Refusal(NOT_FOUND, "No run is stored under that attempt key.")
            if row["status"] != "recovery_hold":
                raise Refusal(RECOVERY_HOLD, "Only a held run can be abandoned.")
            self.audit(
                principal_id=actor,
                kind="run",
                tool="operator.recover",
                code="abandoned",
                subject_digest=None,
                detail={"attempt_key": attempt_key, "phase": "before_abandon"},
            )
            self._db.execute(
                "UPDATE runs SET status = 'failed', result_digest = NULL WHERE attempt_key = ? AND status = 'recovery_hold'",
                (attempt_key,),
            )
            self._db.commit()
        return {"attempt_key": attempt_key, "status": "failed", "owner": actor}

    def write_checkpoint(self, destination: Path) -> str:
        import tarfile

        destination = Path(destination)
        with self._lock:
            self._db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            with tarfile.open(destination, "w") as archive:
                for name in ("blobs", "receipts", "journal"):
                    archive.add(self.root / name, arcname=name)
        return sha256_digest(destination.read_bytes())

    @staticmethod
    def restore_checkpoint(archive: Path, root: Path, *, expected_digest: str) -> "Store":
        import tarfile

        archive = Path(archive)
        actual = sha256_digest(archive.read_bytes())
        if actual != expected_digest:
            raise Refusal(DIGEST_MISMATCH, "Checkpoint digest does not match the archive bytes.")
        root = Path(root)
        root.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive, "r") as handle:
            members = handle.getmembers()
            for member in members:
                if member.name.startswith("/") or ".." in Path(member.name).parts or member.issym() or member.islnk():
                    raise Refusal(STORE_UNSAFE, "Checkpoint member escapes the store.")
            handle.extractall(root, filter="data")
        return Store(root)

    def audit_events(self) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT seq, ts, principal_id, kind, tool, code, subject_digest, detail FROM audit ORDER BY seq"
        ).fetchall()
        events = []
        for row in rows:
            item = dict(row)
            item["detail"] = json.loads(item["detail"])
            events.append(item)
        return events

    def stage_row(self, identity: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT identity, stage, actor FROM stages WHERE identity = ?",
                (identity,),
            ).fetchone()
        return None if row is None else dict(row)

    def put_release(self, *, digest: str, scope: str, manifest: dict[str, Any], sealed_by: str, commit: bool = True) -> None:
        def write() -> None:
            self._db.execute(
                """
                INSERT INTO releases (digest, scope, manifest, sealed_by, sealed_at, predecessor)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    digest,
                    scope,
                    canonical_bytes(manifest).decode("ascii"),
                    sealed_by,
                    _now(),
                    manifest.get("predecessor"),
                ),
            )

        if not commit:
            write()
            return
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def get_release(self, digest: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT digest, scope, manifest, sealed_by, predecessor FROM releases WHERE digest = ?",
                (digest,),
            ).fetchone()
        if row is None:
            return None
        return {
            "digest": row["digest"],
            "scope": row["scope"],
            "manifest": json.loads(row["manifest"]),
            "sealed_by": row["sealed_by"],
            "predecessor": row["predecessor"],
        }

    def release_grade_rows(self, digest: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                """
                SELECT grade, principal_id, evidence_digest, recorded_at
                FROM release_grades WHERE digest = ? ORDER BY recorded_at, rowid
                """,
                (digest,),
            ).fetchall()
        return [dict(row) for row in rows]

    def put_release_grade(
        self,
        *,
        digest: str,
        grade: str,
        principal_id: str,
        evidence_digest: str | None,
        commit: bool = True,
    ) -> None:
        def write() -> None:
            self._db.execute(
                """
                INSERT INTO release_grades (digest, grade, principal_id, evidence_digest, recorded_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (digest, grade, principal_id, evidence_digest, _now()),
            )

        if not commit:
            write()
            return
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def activate_release(self, *, scope: str, digest: str, minimum_grade: str, commit: bool = True) -> str:
        activated_at = _now()

        def write() -> None:
            self._db.execute(
                """
                INSERT INTO release_activation (scope, digest, minimum_grade, activated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(scope) DO UPDATE SET
                    digest = excluded.digest,
                    minimum_grade = excluded.minimum_grade,
                    activated_at = excluded.activated_at
                """,
                (scope, digest, minimum_grade, activated_at),
            )

        if not commit:
            write()
            return activated_at
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise
        return activated_at

    def active_release(self, scope: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT scope, digest, minimum_grade, activated_at FROM release_activation WHERE scope = ?",
                (scope,),
            ).fetchone()
        return None if row is None else dict(row)

    def active_releases(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT scope, digest, minimum_grade, activated_at FROM release_activation ORDER BY scope"
            ).fetchall()
        return [dict(row) for row in rows]

    def clear_activation(self, scope: str, *, commit: bool = True) -> None:
        def write() -> None:
            self._db.execute("DELETE FROM release_activation WHERE scope = ?", (scope,))

        if not commit:
            write()
            return
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def release_closed(self, digest: str) -> str | None:
        with self._lock:
            row = self._db.execute("SELECT status FROM release_closed WHERE digest = ?", (digest,)).fetchone()
        return None if row is None else str(row["status"])

    def mark_release_closed(self, digest: str, status: str, *, commit: bool = True) -> None:
        def write() -> None:
            self._db.execute(
                "INSERT INTO release_closed (digest, status) VALUES (?, ?) ON CONFLICT(digest) DO UPDATE SET status = excluded.status",
                (digest, status),
            )

        if not commit:
            write()
            return
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def stale_session_for_principal(self, principal_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                "SELECT * FROM release_sessions WHERE principal_id = ? AND status = 'stale' ORDER BY rowid LIMIT 1",
                (principal_id,),
            ).fetchone()
        return None if row is None else dict(row)

    def record_release_retrieval(self, *, principal_id: str, session_id: str, digest: str, commit: bool = True) -> None:
        def write() -> None:
            self._db.execute(
                "INSERT INTO release_retrievals (principal_id, session_id, digest, retrieved_at) VALUES (?, ?, ?, ?)",
                (principal_id, session_id, digest, _now()),
            )

        if not commit:
            write()
            return
        with self._lock:
            write()
            self._db.commit()

    def release_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute("SELECT * FROM release_sessions WHERE session_id = ?", (session_id,)).fetchone()
        return None if row is None else dict(row)

    def pin_release_session(
        self,
        *,
        session_id: str,
        principal_id: str,
        digest: str,
        release_id: str,
        grade: str,
        activated_at: str,
        status: str = "active",
        successor: str | None = None,
        commit: bool = True,
    ) -> None:
        def write() -> None:
            self._db.execute(
                """
                INSERT INTO release_sessions
                    (session_id, principal_id, digest, release_id, grade, activated_at, status, successor)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (session_id, principal_id, digest, release_id, grade, activated_at, status, successor),
            )

        if not commit:
            write()
            return
        with self._lock:
            write()
            self._db.commit()

    def mark_release_sessions_stale(self, digest: str, successor: str | None, *, commit: bool = True) -> None:
        def write() -> None:
            self._db.execute(
                "UPDATE release_sessions SET status = 'stale', successor = ? WHERE digest = ? AND status = 'active'",
                (successor, digest),
            )

        if not commit:
            write()
            return
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def retrieval_holders(self, digests: set[str]) -> list[dict[str, str]]:
        if not digests:
            return []
        marks = ",".join("?" for _ in digests)
        with self._lock:
            rows = self._db.execute(
                f"""
                SELECT DISTINCT principal_id, session_id, digest
                FROM release_retrievals WHERE digest IN ({marks})
                ORDER BY principal_id, session_id, digest
                """,
                tuple(sorted(digests)),
            ).fetchall()
        return [dict(row) for row in rows]

    def put_release_notice(
        self,
        *,
        principal_id: str,
        session_id: str,
        digest: str,
        successor: str | None,
        kind: str,
        commit: bool = True,
    ) -> None:
        def write() -> None:
            self._db.execute(
                """
                INSERT INTO release_notices
                    (principal_id, session_id, digest, successor, kind, recorded_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (principal_id, session_id, digest, successor, kind, _now()),
            )

        if not commit:
            write()
            return
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def put_join(self, *, left_digest: str, right_digest: str, evidence: list[str], actor: str, commit: bool = True) -> None:
        # The primary key is the pair, independent of which side was named first.
        stored_left, stored_right = sorted((left_digest, right_digest))

        def write() -> None:
            self._db.execute(
                """
                INSERT INTO release_joins (left_digest, right_digest, evidence, actor, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (stored_left, stored_right, canonical_bytes(evidence).decode("ascii"), actor, _now()),
            )

        if not commit:
            write()
            return
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                write()
                self._db.commit()
            except Exception:
                self._db.rollback()
                raise

    def find_join(self, left_digest: str, right_digest: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._db.execute(
                """
                SELECT left_digest, right_digest, evidence, actor FROM release_joins
                WHERE (left_digest = ? AND right_digest = ?) OR (left_digest = ? AND right_digest = ?)
                """,
                (left_digest, right_digest, right_digest, left_digest),
            ).fetchone()
        if row is None:
            return None
        found = dict(row)
        found["evidence"] = json.loads(found["evidence"])
        return found

    def release_notices(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT principal_id, session_id, digest, successor, kind FROM release_notices ORDER BY seq"
            ).fetchall()
        return [dict(row) for row in rows]

