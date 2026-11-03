# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Content-addressed evidence blobs plus an append-only audit journal.

Blobs are written once. Admissions, runs, refusals, and reviews are journal
rows in SQLite and a mirrored JSONL file. Neither store trusts a caller-supplied
path: digests are hex identifiers, and the blob path is derived from that hex.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from odsp.canonical import canonical_bytes, sha256_digest
from odsp.instruments.covariance import validate_capture
from odsp.refusals import DIGEST_MISMATCH, INVALID_ARGUMENT, NOT_FOUND, Refusal

_DIGEST = __import__("re").compile(r"^sha256:([0-9a-f]{64})$")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Store:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        os.chmod(self.root, 0o700)
        (self.root / "blobs").mkdir(exist_ok=True)
        (self.root / "receipts").mkdir(exist_ok=True)
        journal = self.root / "journal"
        journal.mkdir(exist_ok=True)
        self.jsonl_path = journal / "audit.jsonl"
        self.db_path = journal / "audit.sqlite"
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.db_path, check_same_thread=False)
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

    def retain_observation(self, payload: Any, *, operator_id: str) -> dict[str, Any]:
        cleaned = validate_capture(payload)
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
    ) -> dict[str, Any]:
        path = self.blob_path(digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            existing = path.read_bytes()
            if existing != body:
                raise Refusal(DIGEST_MISMATCH, "Content address already stores different bytes.")
        else:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o444)
            try:
                os.write(fd, body)
                os.fsync(fd)
            finally:
                os.close(fd)
        retained_at = _now()
        receipt = {
            "schema": "odsp.receipt.v1",
            "payload_digest": digest,
            "kind": kind,
            "retained_by": retained_by,
            "retained_at": retained_at,
        }
        with self._lock:
            row = self._db.execute("SELECT digest, retained_at, retained_by, kind FROM artifacts WHERE digest = ?", (digest,)).fetchone()
            if row is None:
                self._db.execute(
                    """
                    INSERT INTO artifacts (digest, kind, schema, capture_type, bound_principal, retained_by, retained_at, byte_count)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (digest, kind, schema, capture_type, bound_principal, retained_by, retained_at, len(body)),
                )
                self._write_receipt(digest, receipt)
                self._db.commit()
            else:
                receipt["retained_at"] = row["retained_at"]
                receipt["retained_by"] = row["retained_by"]
                receipt["kind"] = row["kind"]
        return {"digest": digest, "kind": kind, "receipt": receipt}

    def _write_receipt(self, digest: str, receipt: dict[str, Any]) -> None:
        path = self.receipt_path(digest)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            return
        data = canonical_bytes(receipt)
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o444)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)

    def read_blob(self, digest: str) -> bytes:
        path = self.blob_path(digest)
        if not path.is_file():
            raise Refusal(NOT_FOUND, "No artifact is stored under that id.")
        return path.read_bytes()

    def read_receipt(self, digest: str) -> dict[str, Any]:
        path = self.receipt_path(digest)
        if not path.is_file():
            raise Refusal(DIGEST_MISMATCH, "Receipt is missing for a stored digest.")
        receipt = json.loads(path.read_text(encoding="utf-8"))
        if receipt.get("payload_digest") != digest:
            raise Refusal(DIGEST_MISMATCH, "Receipt digest does not match the content address.")
        return receipt

    def artifact_row(self, digest: str) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM artifacts WHERE digest = ?", (digest,)).fetchone()

    def list_visible(self, principal_id: str, *, kind: str | None, limit: int, offset: int) -> list[dict[str, Any]]:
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
        row = self._db.execute("SELECT plan_digest FROM admissions WHERE plan_digest = ?", (digest,)).fetchone()
        return row is not None

    def get_run(self, attempt_key: str) -> sqlite3.Row | None:
        return self._db.execute("SELECT * FROM runs WHERE attempt_key = ?", (attempt_key,)).fetchone()

    def put_run(
        self,
        *,
        attempt_key: str,
        plan_digest: str,
        principal_id: str,
        status: str,
        result_digest: str | None,
        detail: dict[str, Any],
    ) -> None:
        with self._lock:
            self._db.execute(
                """
                INSERT INTO runs (attempt_key, plan_digest, principal_id, status, result_digest, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (attempt_key, plan_digest, principal_id, status, result_digest, canonical_bytes(detail).decode("ascii"), _now()),
            )
            self._db.commit()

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
        ts = _now()
        encoded = canonical_bytes(detail).decode("ascii")
        with self._lock:
            cursor = self._db.execute(
                """
                INSERT INTO audit (ts, principal_id, kind, tool, code, subject_digest, detail)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (ts, principal_id, kind, tool, code, subject_digest, encoded),
            )
            seq = cursor.lastrowid
            event = {
                "seq": seq,
                "ts": ts,
                "principal_id": principal_id,
                "kind": kind,
                "tool": tool,
                "code": code,
                "subject_digest": subject_digest,
                "detail": detail,
            }
            self._append_jsonl(event)
            self._db.commit()

    def _append_jsonl(self, event: dict[str, Any]) -> None:
        line = canonical_bytes(event) + b"\n"
        fd = os.open(self.jsonl_path, os.O_CREAT | os.O_APPEND | os.O_WRONLY, 0o644)
        try:
            os.write(fd, line)
            os.fsync(fd)
        finally:
            os.close(fd)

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

