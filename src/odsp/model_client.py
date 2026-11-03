# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Reference internal model client.

This is the only client the kernel ships. It speaks MCP over stdio to a facade
the operator launched. It has no file, shell, network, or grant-editing tool.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

class ModelClient:
    def __init__(self, proc: subprocess.Popen[bytes], *, handshake: bool = True) -> None:
        self.proc = proc
        self._next = 1
        self._stderr = bytearray()
        if handshake:
            self.initialize()

    @classmethod
    def launch(cls, *, policy: Path, evidence_root: Path, pythonpath: str) -> "ModelClient":
        env = {
            "PATH": "/usr/bin:/bin",
            "PYTHONPATH": pythonpath,
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "odsp.mcp_server",
                "--policy",
                str(policy),
                "--evidence-root",
                str(evidence_root),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        assert proc.stdin is not None and proc.stdout is not None and proc.stderr is not None
        client = cls(proc, handshake=False)

        def _drain() -> None:
            assert proc.stderr is not None
            client._stderr.extend(proc.stderr.read())

        client._drain = threading.Thread(target=_drain, daemon=True)
        client._drain.start()
        client.initialize()
        return client

    def close(self) -> None:
        if self.proc.stdin is not None and not self.proc.stdin.closed:
            self.proc.stdin.close()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)
        drain = getattr(self, "_drain", None)
        if drain is not None:
            drain.join(timeout=2)
        if self.proc.stdout is not None and not self.proc.stdout.closed:
            self.proc.stdout.close()
        if self.proc.stderr is not None and not self.proc.stderr.closed:
            self.proc.stderr.close()

    def initialize(self) -> dict[str, Any]:
        result = self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "odsp-internal-model", "version": "0.1.0"},
            },
        )
        self.notify("notifications/initialized", {})
        return result

    def list_tools(self) -> list[str]:
        result = self.request("tools/list", {})
        return [item["name"] for item in result["tools"]]

    def call(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Call one facade tool. Unknown names are sent through so the server can refuse them."""
        result = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        text = result["content"][0]["text"]
        payload = json.loads(text)
        payload["_is_error"] = bool(result.get("isError"))
        return payload

    def request(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        msg_id = self._next
        self._next += 1
        self._send({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params})
        while True:
            message = self._recv()
            if message.get("id") == msg_id:
                if "error" in message:
                    raise RuntimeError(message["error"])
                return message["result"]

    def notify(self, method: str, params: dict[str, Any]) -> None:
        self._send({"jsonrpc": "2.0", "method": method, "params": params})

    def _send(self, payload: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        body = json.dumps(payload).encode("utf-8")
        self.proc.stdin.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)
        self.proc.stdin.flush()

    def _recv(self) -> dict[str, Any]:
        assert self.proc.stdout is not None
        headers: dict[str, str] = {}
        while True:
            line = self.proc.stdout.readline()
            if line == b"":
                stderr = b""
                if self.proc.stderr is not None:
                    stderr = self.proc.stderr.read()
                raise RuntimeError(f"facade closed: {stderr.decode('utf-8', errors='replace')[:500]}")
            if line in (b"\r\n", b"\n"):
                break
            decoded = line.decode("utf-8")
            key, value = decoded.split(":", 1)
            headers[key.strip().lower()] = value.strip()
        length = int(headers["content-length"])
        body = self.proc.stdout.read(length)
        return json.loads(body.decode("utf-8"))
