# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Stdio MCP facade. The bound principal comes from the launch policy, not from a tool call."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

from odsp import __version__
from odsp.facade import Facade
from odsp.policy import PolicyError, load_policy
from odsp.refusals import INTERNAL_ERROR, Refusal
from odsp.store import Store
from odsp.surface import ALLOWED_ARGUMENTS, ATTEMPT_KEY_PATTERN, NOTE_PATTERN, TOOLS

# Newline-delimited JSON-RPC, one object per line. This is the revision the
# stdio exchange in tests/test_mcp.py and tests/test_review_fixes.py speaks.
_PROTOCOL = "2025-06-18"
_MAX_MESSAGE_BYTES = 1_000_000
_MAX_NESTING = 32
_INSTRUCTIONS = (
    "Refusals are final except store_busy, which is retryable. You cannot change the principal, grants, paths, endpoints, "
    "or policy. You cannot write canonical evidence, admit an observation, or actuate equipment."
)


def _schemas() -> dict[str, dict[str, Any]]:
    digest = {"type": "string", "pattern": "^sha256:[0-9a-f]{64}$"}
    empty = {"type": "object", "additionalProperties": False, "properties": {}}
    page = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "kind": {"type": "string", "enum": ["observation", "result"]},
            "cursor": {"type": "string", "pattern": "^[0-9]{1,12}$"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50},
        },
    }
    one = lambda key: {  # noqa: E731
        "type": "object",
        "additionalProperties": False,
        "required": [key],
        "properties": {key: digest},
    }
    schemas = {
        "capabilities_list": empty,
        "evidence_list": page,
        "evidence_get": one("evidence_id"),
        "capture_inspect": {
            "type": "object",
            "additionalProperties": False,
            "required": ["evidence_id"],
            "properties": {"evidence_id": digest, "claimed_digest": digest},
        },
        "artifact_read": page,
        "observe": one("evidence_id"),
        "plan_create": {
            "type": "object",
            "additionalProperties": False,
            "required": ["instrument_id", "evidence_ids", "parameters"],
            "properties": {
                "instrument_id": {
                    "type": "string",
                    "enum": [
                        "physical.covariance_propagate@1.0.1",
                        "geo.crs_reproject@1.0.0",
                        "geo.control_reconcile@1.0.1",
                        "geo.epoch_change@1.0.0",
                        "geo.band_index@1.0.0",
                        "geo.cloud_qa@1.0.0",
                        "geo.scene_control@1.0.0",
                        "logistics.operational_records@1.0.0",
                    ],
                },
                "evidence_ids": {"type": "array", "minItems": 1, "maxItems": 2, "items": digest},
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "model": {"type": "string", "enum": ["identity", "scale_half"]},
                        "target_crs": {"type": "string", "enum": ["EPSG:3857"]},
                        "confidence": {"type": "string", "enum": ["0.95"]},
                        "index": {"type": "string", "enum": ["ndvi"]},
                        "qa": {"type": "string", "enum": ["bounds"]},
                        "bind": {"type": "string", "enum": ["retained"]},
                        "read": {"type": "string", "enum": ["fixture"]},
                    },
                },
            },
        },
        "run_submit": {
            "type": "object",
            "additionalProperties": False,
            "required": ["plan_id", "attempt_key"],
            "properties": {
                "plan_id": digest,
                "attempt_key": {"type": "string", "pattern": "^[A-Za-z0-9._:-]{1,80}$"},
            },
        },
        "run_get": {
            "type": "object",
            "additionalProperties": False,
            "required": ["attempt_key"],
            "properties": {"attempt_key": {"type": "string", "pattern": ATTEMPT_KEY_PATTERN}},
        },
        "compare": {
            "type": "object",
            "additionalProperties": False,
            "required": ["left_id", "right_id"],
            "properties": {"left_id": digest, "right_id": digest},
        },
        "review_request": {
            "type": "object",
            "additionalProperties": False,
            "required": ["subject_id"],
            "properties": {
                "subject_id": digest,
                "note": {"type": "string", "maxLength": 400, "pattern": NOTE_PATTERN},
            },
        },
        "review_status": one("review_id"),
    }
    optional = {
        "session": {"type": "string", "pattern": "^[A-Za-z0-9._:-]{1,80}$"},
        "release_scope": {"type": "string", "enum": ["movement.logistics", "market.risk", "land.legal"]},
    }
    for name in (
        "capabilities_list",
        "evidence_list",
        "evidence_get",
        "capture_inspect",
        "artifact_read",
        "observe",
        "run_get",
        "compare",
        "review_status",
    ):
        schemas[name].setdefault("properties", {}).update(optional)
    return schemas


def tool_descriptors() -> list[dict[str, Any]]:
    descriptions = {
        "capabilities_list": "List host-pinned instruments the bound principal may use.",
        "evidence_list": "Page retained observations and this principal's results.",
        "evidence_get": "Read one retained artifact by content digest.",
        "capture_inspect": "Verify a retained geographic capture against its receipt.",
        "artifact_read": "Page typed retained artifacts.",
        "observe": "Return a held, non-admitted projection of one artifact.",
        "plan_create": "Propose a plan over retained evidence. The plan is not admitted.",
        "run_submit": "Run an admitted plan. The same attempt key is idempotent.",
        "run_get": "Read a prior run for this principal.",
        "compare": "Compare two retained results under the host covariance-trace policy.",
        "review_request": "Ask a human to inspect a retained artifact. Returns a held receipt.",
        "review_status": "Read the outcome of a prior review. This does not write it.",
    }
    schemas = _schemas()
    listed = []
    for name in TOOLS:
        if set(schemas[name].get("properties", {})) != ALLOWED_ARGUMENTS[name]:
            raise RuntimeError(f"schema drift for {name}")
        listed.append(
            {
                "name": name,
                "description": descriptions[name],
                "inputSchema": schemas[name],
            }
        )
    return listed


def serve(facade: Facade, stdin: Any = None, stdout: Any = None) -> None:
    raw = stdin if stdin is not None else sys.stdin.buffer
    writer = stdout if stdout is not None else sys.stdout.buffer
    reader = _LineReader(raw)
    descriptors = tool_descriptors()
    while True:
        try:
            item = reader.line()
        except Exception:
            _write_message(writer, _err(None, -32700, "Parse error"))
            continue
        if item is None:
            return
        if item in {"too_large", "truncated"}:
            _write_message(writer, _err(None, -32700, "Parse error"))
            continue
        try:
            response = _handle_line(facade, descriptors, item)
        except Exception:
            _write_message(writer, _err(None, -32603, "Internal error"))
            continue
        if response is not None:
            try:
                _write_message(writer, response)
            except Exception:
                return


def _dispatch(facade: Facade, descriptors: list[dict[str, Any]], message: dict[str, Any]) -> dict[str, Any] | None:
    # A response has an id and no method. It is not a request, so it gets no reply.
    if "method" not in message:
        return None
    method = message.get("method")
    msg_id = message.get("id")
    if method == "notifications/initialized" or (isinstance(method, str) and method.startswith("notifications/")):
        return None
    if msg_id is None:
        return None
    if method == "initialize":
        return _ok(
            msg_id,
            {
                "protocolVersion": _PROTOCOL,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "odsp-internal", "version": __version__},
                "instructions": _INSTRUCTIONS,
            },
        )
    if method == "ping":
        return _ok(msg_id, {})
    if method == "tools/list":
        return _ok(msg_id, {"tools": descriptors})
    if method == "tools/call":
        if "params" in message and not isinstance(message["params"], dict):
            return _err(msg_id, -32602, "Invalid params")
        params = message.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str):
            name = ""
        try:
            result = facade.call(name, arguments)
        except Refusal as refusal:
            return _ok(msg_id, _tool_error(refusal.as_dict()))
        except Exception as exc:
            try:
                facade.store.audit(
                    principal_id=facade.policy.principal_id,
                    kind="refusal",
                    tool=name,
                    code=INTERNAL_ERROR,
                    subject_digest=None,
                    detail={"exception": type(exc).__name__},
                )
            except Exception:
                pass
            return _err(msg_id, -32603, "Internal error")
        return _ok(msg_id, _tool_ok(result))
    return _err(msg_id, -32601, "Method not found")


def _tool_ok(result: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {"content": [{"type": "text", "text": text}], "structuredContent": result, "isError": False}


def _tool_error(payload: dict[str, Any]) -> dict[str, Any]:
    text = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {"content": [{"type": "text", "text": text}], "structuredContent": payload, "isError": True}


def _ok(msg_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _err(msg_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


class _LineReader:
    def __init__(self, raw: Any) -> None:
        self.raw = raw
        self.buf = b""

    def line(self) -> bytes | str | None:
        limit = _MAX_MESSAGE_BYTES
        while b"\n" not in self.buf:
            if len(self.buf) > limit:
                self._discard_through_newline()
                return "too_large"
            # read1 returns whatever is already available. read(n) would wait
            # until n bytes or EOF, which deadlocks a line-oriented client.
            chunk = self.raw.read1(min(65536, limit + 1 - len(self.buf)))
            if not chunk:
                if not self.buf:
                    return None
                self.buf = b""
                return "truncated"
            self.buf += chunk
        line, self.buf = self.buf.split(b"\n", 1)
        if len(line) > limit:
            return "too_large"
        if line.endswith(b"\r"):
            line = line[:-1]
        return line

    def _discard_through_newline(self) -> None:
        while b"\n" not in self.buf:
            chunk = self.raw.read1(65536)
            if not chunk:
                self.buf = b""
                return
            self.buf = (self.buf + chunk)[-65536:]
        _prefix, self.buf = self.buf.split(b"\n", 1)


def _handle_line(facade: Facade, descriptors: list[dict[str, Any]], line: bytes) -> dict[str, Any] | None:
    try:
        text = line.decode("utf-8")
    except UnicodeError:
        return _err(None, -32700, "Parse error")
    if text.strip() == "":
        return None
    if _nesting_depth(text) > _MAX_NESTING:
        return _err(None, -32700, "Parse error")
    try:
        message = json.loads(text)
    except (json.JSONDecodeError, RecursionError, ValueError):
        return _err(None, -32700, "Parse error")
    if isinstance(message, list) or not isinstance(message, dict):
        return _err(None, -32600, "Invalid Request")
    return _dispatch(facade, descriptors, message)


def _nesting_depth(text: str) -> int:
    depth = 0
    maximum = 0
    in_string = False
    escaped = False
    for char in text:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue
        if char == '"':
            in_string = True
        elif char in "{[":
            depth += 1
            if depth > maximum:
                maximum = depth
        elif char in "}]":
            depth = max(0, depth - 1)
    return maximum


def _write_message(writer: Any, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, separators=(",", ":"), allow_nan=False)
    if "\n" in body or "\r" in body:
        raise RuntimeError("stdio message contains a newline")
    writer.write(body.encode("utf-8") + b"\n")
    writer.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ODSP internal MCP facade")
    parser.add_argument("--policy", required=True)
    parser.add_argument("--evidence-root", required=True)
    args = parser.parse_args(argv)
    try:
        from pathlib import Path

        policy = load_policy(Path(args.policy))
        store = Store(Path(args.evidence_root))
        facade = Facade(policy, store)
    except (PolicyError, Refusal) as exc:
        sys.stderr.write(f"odsp-internal failed to start: {exc}\n")
        return 2
    sys.stderr.write(f"odsp-internal ready principal={policy.principal_id}\n")
    sys.stderr.flush()
    serve(facade)
    return 0


if __name__ == "__main__":
    sys.exit(main())
