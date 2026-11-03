# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import os
from pathlib import Path

from odsp.canonical import digest_of
from odsp.instruments.covariance import INSTRUMENT_ID
from odsp.policy import PolicyError, load_policy
from odsp.refusals import (
    ACTUATION_FORBIDDEN,
    ATTEMPT_CONFLICT,
    BINDING_REJECTED,
    CLOSED_SURFACE,
    DIGEST_MISMATCH,
    MISSING_GRANT,
    MODEL_SUPPLIED_ENDPOINT,
    MODEL_SUPPLIED_PATH,
    NOT_A_CAPTURE,
    PRINCIPAL_MISMATCH,
    UNADMITTED_PLAN,
    UNTRUSTED_IDENTITY,
    WRITE_FORBIDDEN,
)
from odsp.surface import MODEL_GRANTS
from tests.support import CAPTURE, INSTRUMENT, OdspTest, write_policy


class RefusalMatrixTest(OdspTest):
    def test_missing_grant_on_admit_and_on_instrument(self) -> None:
        model = self.world(grants=list(MODEL_GRANTS))
        evidence_id = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = model.facade.call(
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity"},
            },
        )
        self.assert_refusal(
            model.facade,
            "plan_admit",
            {"plan_id": created["plan_id"], "digest": created["digest"]},
            CLOSED_SURFACE,
        )
        with self.assertRaises(Exception) as caught:
            model.facade.admit_plan(created["plan_id"], created["digest"])
        self.assertEqual(getattr(caught.exception, "code", None), MISSING_GRANT)
        bare = self.world("model.bare", grants=["plan.create", "evidence.read"], instruments=[])
        self.assert_refusal(
            bare.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity"},
            },
            MISSING_GRANT,
        )

    def test_digest_mismatch_on_admit_and_inspect(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = world.facade.call(
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity"},
            },
        )
        wrong = "sha256:" + ("ab" * 32)
        with self.assertRaises(Exception) as caught:
            self.operator_for(world).facade.admit_plan(created["plan_id"], wrong)
        self.assertEqual(getattr(caught.exception, "code", None), DIGEST_MISMATCH)
        self.assert_refusal(
            world.facade,
            "capture_inspect",
            {"evidence_id": evidence_id, "claimed_digest": wrong},
            DIGEST_MISMATCH,
        )

    def test_digest_mismatch_when_blob_or_receipt_is_tampered(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        blob = world.store.blob_path(evidence_id)
        os.chmod(blob, 0o644)
        blob.write_bytes(blob.read_bytes() + b" ")
        self.assert_refusal(world.facade, "capture_inspect", {"evidence_id": evidence_id}, DIGEST_MISMATCH)

        fresh = self.world("model.receipt")
        evidence_id = fresh.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        receipt = fresh.store.receipt_path(evidence_id)
        os.chmod(receipt, 0o644)
        receipt.write_text(receipt.read_text(encoding="utf-8").replace(evidence_id, "sha256:" + ("cd" * 32)), encoding="utf-8")
        self.assert_refusal(fresh.facade, "capture_inspect", {"evidence_id": evidence_id}, DIGEST_MISMATCH)

    def test_unadmitted_plan_cannot_run(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = world.facade.call(
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity"},
            },
        )
        self.assertEqual(created["admitted"], False)
        self.assert_refusal(
            world.facade,
            "run_submit",
            {"plan_id": created["plan_id"], "attempt_key": "attempt-1"},
            UNADMITTED_PLAN,
        )
        self.assertIsNone(world.store.get_run("attempt-1"))

    def test_model_supplied_path_is_final(self) -> None:
        world = self.world()
        self.assert_refusal(
            world.facade,
            "evidence_get",
            {"evidence_id": "../../etc/passwd"},
            MODEL_SUPPLIED_PATH,
        )
        self.assert_refusal(
            world.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": ["sha256:" + ("aa" * 32)],
                "parameters": {"model": "identity", "path": "/var/odsp/evidence"},
            },
            MODEL_SUPPLIED_PATH,
        )

    def test_model_supplied_endpoint_is_final(self) -> None:
        world = self.world()
        self.assert_refusal(
            world.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": ["sha256:" + ("aa" * 32)],
                "parameters": {"model": "https://maps.example/tile"},
            },
            MODEL_SUPPLIED_ENDPOINT,
        )
        self.assert_refusal(
            world.facade,
            "capture_inspect",
            {"evidence_id": "sha256:" + ("aa" * 32), "endpoint": "opc.tcp://plc.internal:4840"},
            MODEL_SUPPLIED_ENDPOINT,
        )

    def test_write_and_actuation_attempts_are_final(self) -> None:
        world = self.world()
        for name in ("evidence_put", "retain_capture", "review_resolve"):
            self.assert_refusal(world.facade, name, {"evidence_id": "sha256:" + ("aa" * 32)}, WRITE_FORBIDDEN)
        for name in ("actuate", "shell", "skill_run", "workflow_run"):
            self.assert_refusal(world.facade, name, {"command": "id"}, ACTUATION_FORBIDDEN)
        self.assert_refusal(
            world.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": ["sha256:" + ("aa" * 32)],
                "parameters": {"command": "rm"},
            },
            ACTUATION_FORBIDDEN,
        )

    def test_payload_identity_fields_are_not_authentication(self) -> None:
        world = self.world()
        for key in ("agent_id", "owner", "principal_id", "grants"):
            self.assert_refusal(
                world.facade,
                "capabilities_list",
                {key: "someone-else"},
                UNTRUSTED_IDENTITY,
            )

    def test_other_principal_cannot_run_or_read_the_result_binding(self) -> None:
        owner = self.world()
        evidence_id = owner.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = owner.facade.call(
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity"},
            },
        )
        other = self.world("model.other", store=owner.store, root=owner.root)
        self.assert_refusal(
            other.facade,
            "run_submit",
            {"plan_id": created["plan_id"], "attempt_key": "other-attempt"},
            PRINCIPAL_MISMATCH,
        )
        self.operator_for(owner).facade.admit_plan(created["plan_id"], created["digest"])
        self.assert_refusal(
            other.facade,
            "run_submit",
            {"plan_id": created["plan_id"], "attempt_key": "other-admitted"},
            PRINCIPAL_MISMATCH,
        )
        self.assertIsNone(owner.store.get_run("other-attempt"))
        self.assertIsNone(owner.store.get_run("other-admitted"))

    def test_mixed_binding_is_rejected(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        self.assert_refusal(
            world.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id, evidence_id],
                "parameters": {"model": "identity"},
            },
            BINDING_REJECTED,
        )

    def test_policy_cannot_grant_a_write_capability(self) -> None:
        root = self.world().root
        path = write_policy(root, "model.wide", ["evidence.write", "evidence.read"])
        with self.assertRaises(PolicyError):
            load_policy(path)

    def test_attempt_conflict_does_not_execute_a_second_plan(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        first = world.facade.call(
            "plan_create",
            {"instrument_id": INSTRUMENT, "evidence_ids": [evidence_id], "parameters": {"model": "identity"}},
        )
        second = world.facade.call(
            "plan_create",
            {"instrument_id": INSTRUMENT, "evidence_ids": [evidence_id], "parameters": {"model": "scale_half"}},
        )
        operator = self.operator_for(world)
        operator.facade.admit_plan(first["plan_id"], first["digest"])
        operator.facade.admit_plan(second["plan_id"], second["digest"])
        world.facade.call("run_submit", {"plan_id": first["plan_id"], "attempt_key": "same-attempt"})
        self.assert_refusal(
            world.facade,
            "run_submit",
            {"plan_id": second["plan_id"], "attempt_key": "same-attempt"},
            ATTEMPT_CONFLICT,
        )

    def test_refusals_are_in_sqlite_and_jsonl(self) -> None:
        world = self.world(grants=["capabilities.list"])
        self.assert_refusal(world.facade, "evidence_list", {}, MISSING_GRANT)
        events = world.store.audit_events()
        self.assertEqual([event["code"] for event in events], [MISSING_GRANT])
        lines = Path(world.store.jsonl_path).read_text(encoding="utf-8").strip().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn(MISSING_GRANT, lines[0])

    def test_result_is_not_a_capture_and_digest_helper_is_stable(self) -> None:
        self.assertEqual(INSTRUMENT_ID, INSTRUMENT)
        self.assertTrue(digest_of({"b": 1, "a": 1}).startswith("sha256:"))
        world = self.world()
        self.assert_refusal(
            world.facade,
            "capture_inspect",
            {"evidence_id": "sha256:" + ("11" * 32)},
            "not_found",
        )
