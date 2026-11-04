# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Transport behind an interface. NATS is optional and is not the source of truth."""

from __future__ import annotations

import re
import socket
import time
from typing import Protocol
from urllib.parse import urlparse

_SUBJECT = re.compile(r"[A-Za-z][A-Za-z0-9._-]{0,127}")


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


def _require_subject(subject: str) -> None:
    if _SUBJECT.fullmatch(subject) is None:
        raise ValueError("invalid nats subject")


class NatsTransport:
    """TCP client for a local nats-server. The coordinator journal remains authoritative.

    pull speaks the same raw INFO/CONNECT/SUB protocol as publish. It is a local
    socket client, not production transport. C5 stays blocked.
    """

    def __init__(self, url: str = "nats://127.0.0.1:4222") -> None:
        self.url = url

    def _open(self) -> socket.socket:
        parsed = urlparse(self.url)
        sock = socket.create_connection((parsed.hostname or "127.0.0.1", parsed.port or 4222), timeout=2)
        sock.settimeout(2)
        return sock

    def publish(self, subject: str, body: bytes) -> None:
        _require_subject(subject)
        with self._open() as sock:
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
        """Subscribe and return bodies that arrive before the socket goes idle.

        The subject check matches publish. Messages published before this
        subscription are not retained by core NATS.
        """
        _require_subject(subject)
        messages: list[bytes] = []
        with self._open() as sock:
            buffer = b""
            while b"\r\n" not in buffer:
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("nats server closed before INFO")
                buffer += chunk
            info, buffer = buffer.split(b"\r\n", 1)
            if not info.startswith(b"INFO"):
                raise ConnectionError("nats server did not send INFO")
            sock.sendall(b"CONNECT {\"verbose\":false,\"pedantic\":false}\r\n")
            sock.sendall(f"SUB {subject} 1\r\n".encode("ascii"))
            sock.sendall(b"PING\r\n")
            sock.settimeout(0.3)
            saw_pong = False
            deadline = time.monotonic() + 1.0
            while time.monotonic() < deadline:
                while b"\r\n" in buffer:
                    line, buffer = buffer.split(b"\r\n", 1)
                    if line.startswith(b"PONG"):
                        saw_pong = True
                        continue
                    if line.startswith(b"-ERR"):
                        raise ConnectionError("nats pull was refused")
                    if line.startswith(b"MSG "):
                        size = int(line.split()[-1])
                        while len(buffer) < size + 2:
                            more = sock.recv(4096)
                            if not more:
                                raise ConnectionError("nats message truncated")
                            buffer += more
                        messages.append(buffer[:size])
                        buffer = buffer[size + 2 :]
                        continue
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    if saw_pong:
                        break
                    continue
                if not chunk:
                    break
                buffer += chunk
        if not saw_pong:
            raise ConnectionError("nats pull was not acknowledged")
        return messages
