# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""SQLite and PostgreSQL storage for the coordinator.

Corrupt JSON raises. It is not returned as an empty object.
Artifact and receipt rows are inserted in one transaction.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    idempotency_key TEXT PRIMARY KEY,
    request_digest TEXT NOT NULL,
    operation TEXT NOT NULL,
    status TEXT NOT NULL,
    fencing_token INTEGER NOT NULL,
    executions INTEGER NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS handoffs (
    grant_id TEXT PRIMARY KEY,
    artifact TEXT NOT NULL,
    receipt TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS outbox (
    seq INTEGER PRIMARY KEY,
    subject TEXT NOT NULL,
    body TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chain (
    seq INTEGER PRIMARY KEY,
    previous_hash TEXT NOT NULL,
    record_hash TEXT NOT NULL,
    payload TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS leases (
    name TEXT PRIMARY KEY,
    token INTEGER NOT NULL,
    holder TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS exclusives (
    name TEXT PRIMARY KEY,
    holder TEXT NOT NULL
);
"""


class CorruptRecord(ValueError):
    """Stored JSON is not an object. Callers must not treat this as absence."""


def loads(raw: str | None) -> dict[str, Any] | None:
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CorruptRecord("coordinator record is corrupt") from exc
    if not isinstance(value, dict) or not value:
        raise CorruptRecord("coordinator record is corrupt")
    return value


class SqliteBackend:
    def __init__(self, path: str) -> None:
        self.path = path
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(_SCHEMA)

    def close(self) -> None:
        self._db.close()

    def execute(self, sql: str, params: tuple = ()) -> Any:
        return self._db.execute(sql.replace("%s", "?"), params)

    def begin_immediate(self) -> None:
        self._db.execute("BEGIN IMMEDIATE")

    def commit(self) -> None:
        self._db.commit()

    def rollback(self) -> None:
        self._db.rollback()


class PostgresBackend:
    def __init__(self, dsn: str, *, schema: str | None = None, create: bool = True) -> None:
        import psycopg2
        import re

        self._db = psycopg2.connect(dsn)
        self._db.autocommit = False
        with self._db.cursor() as cursor:
            if schema is not None:
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,62}", schema) is None:
                    raise ValueError("invalid schema")
                cursor.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")
                cursor.execute(f"SET search_path TO {schema}")
            if create:
                for statement in _SCHEMA.split(";"):
                    text = statement.strip()
                    if text:
                        cursor.execute(text)
        self._db.commit()

    def close(self) -> None:
        self._db.close()

    def execute(self, sql: str, params: tuple = ()) -> Any:
        cursor = self._db.cursor()
        cursor.execute(sql.replace("?", "%s"), params)
        return cursor

    def begin_immediate(self) -> None:
        cursor = self._db.cursor()
        cursor.execute("LOCK TABLE jobs IN EXCLUSIVE MODE")

    def commit(self) -> None:
        self._db.commit()

    def rollback(self) -> None:
        self._db.rollback()
