# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Closed model-facing tool set. Names and grants are fixed at build time."""

from __future__ import annotations

# Model-facing MCP tools. Admission is not one of them.
TOOLS: dict[str, str] = {
    "capabilities_list": "capabilities.list",
    "evidence_list": "evidence.read",
    "evidence_get": "evidence.read",
    "capture_inspect": "capture.inspect",
    "artifact_read": "artifact.read",
    "observe": "artifact.read",
    "plan_create": "plan.create",
    "run_submit": "run.submit",
    "run_get": "run.read",
    "compare": "compare",
    "review_request": "review.request",
    "review_status": "review.read",
}

# Reads name the active release. Writes do not.
MODEL_WRITE_TOOLS = frozenset({"plan_create", "run_submit", "review_request"})
READ_TOOLS = frozenset(name for name in TOOLS if name not in MODEL_WRITE_TOOLS)

# Operator CLI only. These cannot be combined with a model grant.
ADMIT_GRANT = "plan.admit"
OPERATOR_GRANTS = frozenset(
    {
        ADMIT_GRANT,
        "operator.retain",
        "operator.review_resolve",
        "operator.decision",
        "operator.recover",
        "operator.checkpoint",
        "operator.release_seal",
        "operator.release_attest",
        "operator.release_activate",
        "operator.release_supersede",
        "operator.release_recall",
        "operator.release_session_clear",
        "operator.release_join",
        "stage.evidence",
        "stage.admit",
        "stage.representation",
        "stage.computation",
        "stage.result",
        "stage.verification",
    }
)
MODEL_GRANTS = frozenset(TOOLS.values())
KNOWN_GRANTS = MODEL_GRANTS | OPERATOR_GRANTS

# Shared with the facade so the published schema and the checks cannot drift.
ATTEMPT_KEY_PATTERN = r"^[A-Za-z0-9._:-]{1,80}$"
NOTE_PATTERN = r"^[A-Za-z0-9 .,;:()_+\-]{0,400}$"
MAX_ARGUMENT_DEPTH = 32

# Arguments the model is allowed to send. Screening still rejects hostile values.
ALLOWED_ARGUMENTS: dict[str, frozenset[str]] = {
    "capabilities_list": frozenset({"session", "release_scope"}),
    "evidence_list": frozenset({"kind", "cursor", "limit", "session", "release_scope"}),
    "evidence_get": frozenset({"evidence_id", "session", "release_scope"}),
    "capture_inspect": frozenset({"evidence_id", "claimed_digest", "session", "release_scope"}),
    "artifact_read": frozenset({"kind", "cursor", "limit", "session", "release_scope"}),
    "observe": frozenset({"evidence_id", "session", "release_scope"}),
    "plan_create": frozenset({"instrument_id", "evidence_ids", "parameters"}),
    "run_submit": frozenset({"plan_id", "attempt_key"}),
    "run_get": frozenset({"attempt_key", "session", "release_scope"}),
    "compare": frozenset({"left_id", "right_id", "session", "release_scope"}),
    "review_request": frozenset({"subject_id", "note"}),
    "review_status": frozenset({"review_id", "session", "release_scope"}),
}

WRITE_TOOLS = frozenset(
    {
        "evidence_put",
        "evidence_write",
        "retain",
        "retain_capture",
        "admit_observation",
        "observation_admit",
        "blob_write",
        "write",
        "review_resolve",
        "plan_execute_unadmitted",
    }
)

ACTUATE_TOOLS = frozenset(
    {
        "actuate",
        "actuation",
        "shell",
        "exec",
        "command",
        "mqtt_publish",
        "opcua_write",
        "ros_publish",
        "device_command",
        "skill_run",
        "workflow_run",
    }
)

PATH_KEYS = frozenset(
    {
        "path",
        "paths",
        "file",
        "filepath",
        "filename",
        "root",
        "evidence_root",
        "policy",
        "policy_path",
        "cwd",
        "directory",
        "dir",
        "blob_path",
        "output_path",
        "input_path",
        "module",
        "module_path",
        "script",
        "argv",
    }
)

ENDPOINT_KEYS = frozenset(
    {
        "endpoint",
        "url",
        "uri",
        "host",
        "hostname",
        "addr",
        "address",
        "mqtt",
        "opcua",
        "broker",
        "socket",
        "dsn",
        "connection",
        "base_url",
    }
)

IDENTITY_KEYS = frozenset(
    {
        "principal",
        "principal_id",
        "agent_id",
        "owner",
        "grants",
        "grant",
        "subject",
        "user",
        "user_id",
        "token",
        "credential",
        "password",
        "authorization",
        "pin",
        "repository",
        "policy",
        "configuration",
        "checkout",
        "python",
        "python_executable",
        "provider_revision",
        "policy_revision",
        "policy_sha256",
    }
)

ACTUATION_KEYS = frozenset(
    {
        "command",
        "shell",
        "exec",
        "actuate",
        "actuation",
        "write",
        "subprocess",
        "ros",
        "opc",
        "mqtt_publish",
        "syscall",
    }
)

PAGE_LIMIT_MAX = 50
