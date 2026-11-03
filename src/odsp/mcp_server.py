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
from odsp.refusals import Refusal
from odsp.store import Store
from odsp.surface import ALLOWED_ARGUMENTS, TOOLS

_PROTOCOL = "2024-11-05"
_INSTRUCTIONS = (
    "Refusals are final. You cannot change the principal, grants, paths, endpoints, "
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
    return {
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
                "instrument_id": {"type": "string", "const": "physical.covariance_propagate@1.0.0"},
                "evidence_ids": {"type": "array", "minItems": 1, "maxItems": 1, "items": digest},
                "parameters": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["model"],
                    "properties": {"model": {"type": "string", "enum": ["identity", "scale_half"]}},
                },
            },
        },
        "plan_admit": {
            "type": "object",
            "additionalProperties": False,
            "required": ["plan_id", "digest"],
            "properties": {"plan_id": digest, "digest": digest},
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
            "properties": {"attempt_key": {"type": "string"}},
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
            "properties": {"subject_id": digest, "note": {"type": "string", "maxLength": 400}},
        },
        "review_status": one("review_id"),
    }


def tool_descriptors() -> list[dict[str, Any]]:
    descriptions = {
        "capabilities_list": "List host-pinned instruments the bound principal may use.",
        "evidence_list": "Page retained observations and this principal's results.",
        "evidence_get": "Read one retained artifact by content digest.",
        "capture_inspect": "Verify a retained geographic capture against its receipt.",
        "artifact_read": "Page typed retained artifacts.",
        "observe": "Return a held, non-admitted projection of one artifact.",
        "plan_create": "Propose a plan over retained evidence. The plan is not admitted.",
        "plan_admit": "Admit the exact plan digest. Requires the plan.admit grant.",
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
    reader = stdin if stdin is not None else sys.stdin.buffer
    writer = stdout if stdout is not None else sys.stdout.buffer
    descriptors = tool_descriptors()
    while True:
        message = _read_message(reader)
        if message is None:
            return
        response = _dispatch(facade, descriptors, message)
        if response is not None:
            _write_message(writer, response)


def _dispatch(facade: Facade, descriptors: list[dict[str, Any]], message: dict[str, Any]) -> dict[str, Any] | None:
    method = message.get("method")
    msg_id = message.get("id")
    if method == "notifications/initialized" or (method or "").startswith("notifications/"):
        return None
    if msg_id is None:
        return None
    if method == "initialize":
        protocol = (message.get("params") or {}).get("protocolVersion", _PROTOCOL)
        if protocol not in {_PROTOCOL, "2025-06-18"}:
            protocol = _PROTOCOL
        return _ok(
            msg_id,
            {
                "protocolVersion": protocol,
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
        params = message.get("params") or {}
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(name, str):
            name = ""
        try:
            result = facade.call(name, arguments)
        except Refusal as refusal:
            return _ok(msg_id, _tool_error(refusal.as_dict()))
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


def _read_message(reader: Any) -> dict[str, Any] | None:
    headers: dict[str, str] = {}
    while True:
        line = reader.readline()
        if line == b"":
            return None
        if line in (b"\r\n", b"\n"):
            break
        decoded = line.decode("utf-8", errors="replace")
        if ":" not in decoded:
            continue
        key, value = decoded.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    if "content-length" not in headers:
        return None
    length = int(headers["content-length"])
    if length < 0 or length > 1_000_000:
        return None
    body = reader.read(length)
    if len(body) != length:
        return None
    return json.loads(body.decode("utf-8"))


def _write_message(writer: Any, payload: dict[str, Any]) -> None:
    body = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")
    writer.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)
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
