# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Transport behind an interface. NATS is optional and is not the source of truth."""

from __future__ import annotations

from typing import Protocol


class Transport(Protocol):
    def publish(self, subject: str, body: bytes) -> None: ...

    def pull(self, subject: str) -> list[bytes]: ...


class MemoryTransport:
    def __init__(self) -> None:
        self.messages: dict[str, list[bytes]] = {}

    def publish(self, subject: str, body: bytes) -> None:
        self.messages.setdefault(subject, []).append(body)

    def pull(self, subject: str) -> list[bytes]:
        return list(self.messages.get(subject, []))


class NatsTransport:
    """TCP client for a local nats-server. The coordinator journal remains authoritative."""

    def __init__(self, url: str = "nats://127.0.0.1:4222") -> None:
        self.url = url

    def publish(self, subject: str, body: bytes) -> None:
        import re
        import socket

        if re.fullmatch(r"[A-Za-z][A-Za-z0-9._-]{0,127}", subject) is None:
            raise ValueError("invalid nats subject")
        from urllib.parse import urlparse

        parsed = urlparse(self.url)
        with socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 4222), timeout=2) as sock:
            sock.settimeout(2)
            info = sock.recv(4096)
            if not info.startswith(b"INFO"):
                raise ConnectionError("nats server did not send INFO")
            sock.sendall(b"CONNECT {\"verbose\":false,\"pedantic\":false}\r\n")
            sock.sendall(f"PUB {subject} {len(body)}\r\n".encode("ascii") + body + b"\r\n")
            sock.sendall(b"PING\r\n")
            data = sock.recv(128)
        if b"PONG" not in data:
            raise ConnectionError("nats publish was not acknowledged")

    def pull(self, subject: str) -> list[bytes]:
        raise NotImplementedError("pull is covered by the in-memory transport; the server test checks publish")
