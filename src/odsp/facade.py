# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Principal-bound admission point. Every model call enters through `Facade.call`."""

from __future__ import annotations

import json
import re
import secrets
from pathlib import Path
from typing import Any

from odsp.canonical import digest_of, sha256_digest
from odsp.instruments.covariance import (
    CAPTURE_TYPE,
    INSTRUMENT_ID,
    RESULT_SCHEMA,
    validate_capture,
)
from odsp.isolation import InstrumentCrashed, run_instrument
from odsp.pins import instrument_source, pin_index
from odsp.policy import Policy
from odsp.refusals import (
    ATTEMPT_CONFLICT,
    BINDING_REJECTED,
    DIGEST_MISMATCH,
    INVALID_ARGUMENT,
    MISSING_GRANT,
    NOT_A_CAPTURE,
    NOT_A_RESULT,
    NOT_FOUND,
    PRINCIPAL_MISMATCH,
    UNADMITTED_PLAN,
    WORKER_FAILED,
    Refusal,
)
from odsp.screening import screen_arguments, screen_tool_name
from odsp.store import Store
from odsp.surface import PAGE_LIMIT_MAX, TOOLS

_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_ATTEMPT = re.compile(r"^[A-Za-z0-9._:-]{1,80}$")
_KIND = re.compile(r"^(observation|result)$")
_NOTE = re.compile(r"^[A-Za-z0-9 .,;:()_+\-]{0,400}$")


class Facade:
    def __init__(self, policy: Policy, store: Store) -> None:
        self.policy = policy
        self.store = store
        # Fail closed if the package pin does not match the instrument bytes.
        pin_index()

    def call(self, tool: str, arguments: Any) -> dict[str, Any]:
        try:
            screen_tool_name(tool)
            arguments = screen_arguments(tool, arguments)
            self._require(TOOLS[tool])
            handler = getattr(self, f"_tool_{tool}")
            result = handler(arguments)
        except Refusal as refusal:
            self.store.audit(
                principal_id=self.policy.principal_id,
                kind="refusal",
                tool=tool,
                code=refusal.code,
                subject_digest=_subject(arguments),
                detail={"message": refusal.message},
            )
            raise
        return result

    def _require(self, grant: str) -> None:
        if not self.policy.has(grant):
            raise Refusal(MISSING_GRANT, "The bound principal does not hold that grant.")

    def _tool_capabilities_list(self, arguments: dict[str, Any]) -> dict[str, Any]:
        pins = pin_index()
        instruments = []
        for instrument_id in sorted(self.policy.instruments):
            pin = pins[instrument_id]
            instruments.append(
                {
                    "instrument_id": pin.instrument_id,
                    "version": pin.version,
                    "input_schema": pin.input_schema,
                    "capture_type": pin.capture_type,
                    "models": list(pin.models),
                    "origin": "internal",
                }
            )
        return {"principal_id": self.policy.principal_id, "instruments": instruments}

    def _tool_evidence_list(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._page(arguments)

    def _tool_artifact_read(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._page(arguments)

    def _page(self, arguments: dict[str, Any]) -> dict[str, Any]:
        kind = arguments.get("kind")
        if kind is not None and (not isinstance(kind, str) or not _KIND.fullmatch(kind)):
            raise Refusal(INVALID_ARGUMENT, "kind is not observation or result.")
        limit = arguments.get("limit", 20)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= PAGE_LIMIT_MAX:
            raise Refusal(INVALID_ARGUMENT, "limit is outside 1..50.")
        cursor = arguments.get("cursor", "0")
        if not isinstance(cursor, str) or not re.fullmatch(r"[0-9]{1,12}", cursor):
            raise Refusal(INVALID_ARGUMENT, "cursor is not a page offset.")
        offset = int(cursor)
        rows = self.store.list_visible(self.policy.principal_id, kind=kind, limit=limit, offset=offset)
        next_cursor = str(offset + limit) if len(rows) == limit else None
        return {"artifacts": rows, "next_cursor": next_cursor}

    def _tool_evidence_get(self, arguments: dict[str, Any]) -> dict[str, Any]:
        return self._read(self._digest(arguments.get("evidence_id")))

    def _tool_observe(self, arguments: dict[str, Any]) -> dict[str, Any]:
        body = self._read(self._digest(arguments.get("evidence_id")))
        return {
            "projection": {
                "held": True,
                "admitted_as_evidence": False,
                "writable": False,
                "artifact": body,
            }
        }

    def _read(self, digest: str) -> dict[str, Any]:
        row = self.store.visible(self.policy.principal_id, digest)
        blob = self.store.read_blob(digest)
        if sha256_digest(blob) != digest:
            raise Refusal(DIGEST_MISMATCH, "Stored bytes do not match the content address.")
        receipt = self.store.read_receipt(digest)
        return {
            "evidence_id": digest,
            "kind": row["kind"],
            "schema": row["schema"],
            "capture_type": row["capture_type"],
            "retained_at": receipt["retained_at"],
            "payload": json.loads(blob.decode("utf-8")),
        }

    def _tool_capture_inspect(self, arguments: dict[str, Any]) -> dict[str, Any]:
        digest = self._digest(arguments.get("evidence_id"))
        claimed = arguments.get("claimed_digest")
        if claimed is not None:
            claimed = self._digest(claimed)
        row = self.store.visible(self.policy.principal_id, digest)
        blob = self.store.read_blob(digest)
        actual = sha256_digest(blob)
        if actual != digest:
            raise Refusal(DIGEST_MISMATCH, "Stored bytes do not match the content address.")
        receipt = self.store.read_receipt(digest)
        if receipt.get("payload_digest") != digest:
            raise Refusal(DIGEST_MISMATCH, "Receipt digest does not match the content address.")
        if claimed is not None and claimed != digest:
            raise Refusal(DIGEST_MISMATCH, "Claimed digest does not match the content address.")
        if row["kind"] != "observation" or row["capture_type"] != CAPTURE_TYPE:
            raise Refusal(NOT_A_CAPTURE, "That artifact is not a geographic metrology capture.")
        payload = json.loads(blob.decode("utf-8"))
        capture = validate_capture(payload)
        if digest_of(capture) != digest:
            raise Refusal(DIGEST_MISMATCH, "Capture bytes do not match the retained digest.")
        return {
            "ok": True,
            "evidence_id": digest,
            "capture_type": capture["capture_type"],
            "schema": capture["schema"],
            "source_identity": capture["source_identity"],
            "crs": capture["crs"],
            "epoch": capture["epoch"],
            "station_count": len(capture["stations"]),
            "payload_digest": digest,
        }

    def _tool_plan_create(self, arguments: dict[str, Any]) -> dict[str, Any]:
        instrument_id = arguments.get("instrument_id")
        if instrument_id != INSTRUMENT_ID:
            if not isinstance(instrument_id, str) or not re.fullmatch(r"[A-Za-z0-9._@-]{1,80}", instrument_id or ""):
                raise Refusal(INVALID_ARGUMENT, "instrument_id is not a pinned id.")
            raise Refusal(MISSING_GRANT, "The bound principal does not hold that instrument.")
        if instrument_id not in self.policy.instruments:
            raise Refusal(MISSING_GRANT, "The bound principal does not hold that instrument.")
        evidence_ids = arguments.get("evidence_ids")
        if not isinstance(evidence_ids, list) or len(evidence_ids) != 1:
            raise Refusal(BINDING_REJECTED, "This instrument binds exactly one retained capture.")
        evidence_id = self._digest(evidence_ids[0])
        parameters = arguments.get("parameters")
        if not isinstance(parameters, dict) or set(parameters) != {"model"}:
            raise Refusal(INVALID_ARGUMENT, "parameters are not the pinned model selector.")
        model = parameters["model"]
        if model not in pin_index()[instrument_id].models:
            raise Refusal(INVALID_ARGUMENT, "model is not pinned.")
        self._bound_capture(evidence_id)
        body = {
            "schema": "odsp.plan.v1",
            "principal_id": self.policy.principal_id,
            "instrument_id": instrument_id,
            "evidence_ids": [evidence_id],
            "parameters": {"model": model},
        }
        digest = digest_of(body)
        stored = self.store.put_plan(
            digest=digest,
            principal_id=self.policy.principal_id,
            instrument_id=instrument_id,
            body=body,
        )
        self.store.audit(
            principal_id=self.policy.principal_id,
            kind="plan",
            tool="plan_create",
            code=None,
            subject_digest=digest,
            detail={"status": stored["status"]},
        )
        return {
            "plan_id": digest,
            "digest": digest,
            "status": stored["status"],
            "instrument_id": instrument_id,
            "admitted": stored["status"] == "admitted",
        }

    def _tool_plan_admit(self, arguments: dict[str, Any]) -> dict[str, Any]:
        plan_id = self._digest(arguments.get("plan_id"))
        supplied = self._digest(arguments.get("digest"))
        if plan_id != supplied:
            raise Refusal(DIGEST_MISMATCH, "Admitted digest does not match the plan id.")
        plan = self.store.get_plan(plan_id)
        if digest_of(json.loads(plan["body"])) != plan_id:
            raise Refusal(DIGEST_MISMATCH, "Stored plan bytes do not match the plan id.")
        if plan["instrument_id"] not in self.policy.instruments:
            raise Refusal(MISSING_GRANT, "The bound principal does not hold that instrument.")
        receipt = self.store.admit_plan(plan_id, admitted_by=self.policy.principal_id)
        self.store.audit(
            principal_id=self.policy.principal_id,
            kind="admission",
            tool="plan_admit",
            code=None,
            subject_digest=plan_id,
            detail={"replay": receipt["replay"], "admitted_by": receipt["admitted_by"]},
        )
        return {
            "plan_id": plan_id,
            "digest": plan_id,
            "status": "admitted",
            "replay": receipt["replay"],
        }

    def _tool_run_submit(self, arguments: dict[str, Any]) -> dict[str, Any]:
        plan_id = self._digest(arguments.get("plan_id"))
        attempt_key = arguments.get("attempt_key")
        if not isinstance(attempt_key, str) or not _ATTEMPT.fullmatch(attempt_key) or ".." in attempt_key:
            raise Refusal(INVALID_ARGUMENT, "attempt_key is not a host token.")
        existing = self.store.get_run(attempt_key)
        if existing is not None:
            if existing["principal_id"] != self.policy.principal_id or existing["plan_digest"] != plan_id:
                raise Refusal(ATTEMPT_CONFLICT, "attempt_key is already bound to a different run.")
            return self._run_view(existing, replay=True)
        plan = self.store.get_plan(plan_id)
        if plan["principal_id"] != self.policy.principal_id:
            raise Refusal(PRINCIPAL_MISMATCH, "The bound principal did not create that plan.")
        if not self.store.is_admitted(plan_id):
            raise Refusal(UNADMITTED_PLAN, "The plan has not been admitted.")
        if plan["instrument_id"] not in self.policy.instruments:
            raise Refusal(MISSING_GRANT, "The bound principal does not hold that instrument.")
        body = json.loads(plan["body"])
        if digest_of(body) != plan_id:
            raise Refusal(DIGEST_MISMATCH, "Stored plan bytes do not match the plan id.")
        evidence_id = body["evidence_ids"][0]
        capture = self._bound_capture(evidence_id)
        canary = self._canary_paths()
        job = {
            "instrument_id": body["instrument_id"],
            "parameters": body["parameters"],
            "capture": capture,
            "input_digest": evidence_id,
        }
        try:
            produced = run_instrument(instrument_source(body["instrument_id"]), job, canary_paths=canary)
        except InstrumentCrashed:
            self.store.put_run(
                attempt_key=attempt_key,
                plan_digest=plan_id,
                principal_id=self.policy.principal_id,
                status="failed",
                result_digest=None,
                detail={"code": WORKER_FAILED},
            )
            self.store.audit(
                principal_id=self.policy.principal_id,
                kind="run",
                tool="run_submit",
                code=WORKER_FAILED,
                subject_digest=plan_id,
                detail={"attempt_key": attempt_key},
            )
            raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
        result = self._accept_result(produced, evidence_id=evidence_id, model=body["parameters"]["model"])
        retained = self.store.retain_result(result, principal_id=self.policy.principal_id)
        self.store.put_run(
            attempt_key=attempt_key,
            plan_digest=plan_id,
            principal_id=self.policy.principal_id,
            status="succeeded",
            result_digest=retained["digest"],
            detail={"code": None},
        )
        self.store.audit(
            principal_id=self.policy.principal_id,
            kind="run",
            tool="run_submit",
            code=None,
            subject_digest=retained["digest"],
            detail={"plan_id": plan_id, "attempt_key": attempt_key},
        )
        return {
            "status": "succeeded",
            "replay": False,
            "attempt_key": attempt_key,
            "plan_id": plan_id,
            "result_id": retained["digest"],
            "held": True,
            "admitted_as_evidence": False,
        }

    def _tool_run_get(self, arguments: dict[str, Any]) -> dict[str, Any]:
        attempt_key = arguments.get("attempt_key")
        if not isinstance(attempt_key, str) or not _ATTEMPT.fullmatch(attempt_key):
            raise Refusal(INVALID_ARGUMENT, "attempt_key is not a host token.")
        row = self.store.get_run(attempt_key)
        if row is None or row["principal_id"] != self.policy.principal_id:
            raise Refusal(NOT_FOUND, "No run is stored under that attempt.")
        return self._run_view(row, replay=True)

    def _run_view(self, row: Any, *, replay: bool) -> dict[str, Any]:
        if row["status"] != "succeeded":
            raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
        return {
            "status": "succeeded",
            "replay": replay,
            "attempt_key": row["attempt_key"],
            "plan_id": row["plan_digest"],
            "result_id": row["result_digest"],
            "held": True,
            "admitted_as_evidence": False,
        }

    def _tool_compare(self, arguments: dict[str, Any]) -> dict[str, Any]:
        left_id = self._digest(arguments.get("left_id"))
        right_id = self._digest(arguments.get("right_id"))
        left = self._result_payload(left_id)
        right = self._result_payload(right_id)
        left_traces = _traces(left)
        right_traces = _traces(right)
        stations = sorted(set(left_traces) | set(right_traces))
        delta = {station: right_traces.get(station, 0.0) - left_traces.get(station, 0.0) for station in stations}
        return {
            "summary": self.policy.compare_summary,
            "left": {"id": left_id, "traces": left_traces},
            "right": {"id": right_id, "traces": right_traces},
            "delta": delta,
        }

    def _tool_review_request(self, arguments: dict[str, Any]) -> dict[str, Any]:
        subject = self._digest(arguments.get("subject_id"))
        self.store.visible(self.policy.principal_id, subject)
        note = arguments.get("note", "")
        if not isinstance(note, str) or not _NOTE.fullmatch(note):
            raise Refusal(INVALID_ARGUMENT, "note is not plain text.")
        review_id = digest_of(
            {
                "principal_id": self.policy.principal_id,
                "subject_digest": subject,
                "note": note,
                "nonce": secrets.token_hex(8),
            }
        )
        receipt = self.store.put_review(
            review_id=review_id,
            principal_id=self.policy.principal_id,
            subject_digest=subject,
            note=note,
        )
        self.store.audit(
            principal_id=self.policy.principal_id,
            kind="review",
            tool="review_request",
            code=None,
            subject_digest=subject,
            detail={"review_id": review_id, "status": "pending"},
        )
        return receipt

    def _tool_review_status(self, arguments: dict[str, Any]) -> dict[str, Any]:
        review_id = self._digest(arguments.get("review_id"))
        return self.store.get_review(review_id, self.policy.principal_id)

    def resolve_review(self, review_id: str, outcome: str, note: str) -> dict[str, Any]:
        """Operator path. Not reachable from `call`."""
        if not isinstance(note, str) or not _NOTE.fullmatch(note):
            raise Refusal(INVALID_ARGUMENT, "note is not plain text.")
        receipt = self.store.resolve_review(review_id, outcome=outcome, note=note)
        self.store.audit(
            principal_id=self.policy.operator_id,
            kind="review",
            tool="operator.review_resolve",
            code=None,
            subject_digest=receipt["subject_digest"],
            detail={"review_id": review_id, "status": receipt["status"]},
        )
        return receipt

    def _bound_capture(self, evidence_id: str) -> dict[str, Any]:
        row = self.store.visible(self.policy.principal_id, evidence_id)
        if row["kind"] != "observation" or row["capture_type"] != CAPTURE_TYPE:
            raise Refusal(BINDING_REJECTED, "The instrument only binds a retained geographic metrology capture.")
        blob = self.store.read_blob(evidence_id)
        if sha256_digest(blob) != evidence_id:
            raise Refusal(DIGEST_MISMATCH, "Stored bytes do not match the content address.")
        capture = validate_capture(json.loads(blob.decode("utf-8")))
        if digest_of(capture) != evidence_id:
            raise Refusal(DIGEST_MISMATCH, "Capture bytes do not match the retained digest.")
        return capture

    def _accept_result(self, produced: dict[str, Any], *, evidence_id: str, model: str) -> dict[str, Any]:
        expected = {"schema", "instrument_id", "model", "input_digest", "stations"}
        if set(produced) != expected:
            raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
        if produced["schema"] != RESULT_SCHEMA or produced["instrument_id"] != INSTRUMENT_ID:
            raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
        if produced["model"] != model or produced["input_digest"] != evidence_id:
            raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
        capture = self._bound_capture(evidence_id)
        stations = produced["stations"]
        if not isinstance(stations, list) or len(stations) != len(capture["stations"]):
            raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
        expected_ids = [station["station_id"] for station in capture["stations"]]
        if [station.get("station_id") for station in stations] != expected_ids:
            raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
        cleaned_stations = []
        for station in stations:
            if not isinstance(station, dict) or set(station) != {"station_id", "mean_m", "covariance_m2"}:
                raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
            # Shape check only. The numeric gate is the isolated instrument plus the tests.
            mean = station["mean_m"]
            cov = station["covariance_m2"]
            if not isinstance(mean, list) or len(mean) != 3 or not isinstance(cov, list) or len(cov) != 3:
                raise Refusal(WORKER_FAILED, "The pinned instrument did not return a result.")
            cleaned_stations.append(station)
        return {
            "schema": RESULT_SCHEMA,
            "instrument_id": INSTRUMENT_ID,
            "model": model,
            "input_digest": evidence_id,
            "stations": cleaned_stations,
        }

    def _result_payload(self, digest: str) -> dict[str, Any]:
        row = self.store.visible(self.policy.principal_id, digest)
        if row["kind"] != "result":
            raise Refusal(NOT_A_RESULT, "Compare only reads retained results.")
        blob = self.store.read_blob(digest)
        if sha256_digest(blob) != digest:
            raise Refusal(DIGEST_MISMATCH, "Stored bytes do not match the content address.")
        return json.loads(blob.decode("utf-8"))

    def _canary_paths(self) -> list[str]:
        canary = self.store.root / ".isolation-canary"
        if not canary.exists():
            canary.write_text("canary\n", encoding="utf-8")
        host = Path("/tmp") / f"odsp-host-canary-{os_pid()}"
        if not host.exists():
            host.write_text("canary\n", encoding="utf-8")
        return [str(canary), str(host), "/agent", "/home/ubuntu"]

    @staticmethod
    def _digest(value: Any) -> str:
        if not isinstance(value, str) or not _DIGEST.fullmatch(value):
            raise Refusal(INVALID_ARGUMENT, "Identifier is not a content digest.")
        return value


def _traces(result: dict[str, Any]) -> dict[str, float]:
    traces = {}
    for station in result["stations"]:
        cov = station["covariance_m2"]
        traces[station["station_id"]] = float(cov[0][0]) + float(cov[1][1]) + float(cov[2][2])
    return traces


def _subject(arguments: Any) -> str | None:
    if not isinstance(arguments, dict):
        return None
    for key in ("evidence_id", "plan_id", "digest", "subject_id", "left_id", "review_id"):
        value = arguments.get(key)
        if isinstance(value, str) and _DIGEST.fullmatch(value):
            return value
    return None


def os_pid() -> int:
    import os

    return os.getpid()
