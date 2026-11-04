# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import tempfile
from pathlib import Path

from odsp.coordinator.backend import SqliteBackend
from odsp.coordinator.service import Coordinator
from odsp.refusals import DECISION_FORBIDDEN, STAGE_FORBIDDEN, Refusal
from odsp.stages import prepare_stage
from tests.support import CAPTURE, OdspTest

_OPERATOR = frozenset(
    {
        "stage.evidence",
        "stage.admit",
        "stage.representation",
        "stage.computation",
        "stage.result",
        "stage.verification",
        "operator.decision",
    }
)
_ARGUMENTS = {"sample": 1}


def _body(stage: str, **extra: object) -> dict:
    body = {"schema": "odsp.stage_body.v1", "record_type": stage}
    body.update(extra)
    return body


class StageInvariantTest(OdspTest):
    def test_each_stage_keeps_entity_and_refuses_a_mismatched_record_type(self) -> None:
        previous = None
        for stage in ("evidence", "admitted_state", "representation", "computation", "result", "verification"):
            kept = prepare_stage(stage, "place-1", _body(stage, crs="EPSG:4326"), actor="operator.local", grants=_OPERATOR)
            self.assertEqual(kept["entity_id"], "place-1")
            self.assertEqual(kept["actor"], "operator.local")
            if previous is not None:
                self.assertNotEqual(kept["identity"], previous)
            previous = kept["identity"]
            with self.assertRaises(Refusal) as caught:
                prepare_stage(stage, "place-1", _body("computation" if stage != "computation" else "result"), actor="operator.local", grants=_OPERATOR)
            self.assertEqual(caught.exception.code, STAGE_FORBIDDEN)
            self.assertEqual(caught.exception.message, "Stage record_type does not match the stage being retained.")

    def test_a_representation_may_change_frame_and_not_the_entity(self) -> None:
        evidence = prepare_stage("evidence", "place-1", _body("evidence", crs="EPSG:4326"), actor="operator.local", grants=_OPERATOR)
        moved = prepare_stage("representation", "place-1", _body("representation", crs="EPSG:3857"), actor="operator.local", grants=_OPERATOR)
        self.assertEqual(evidence["entity_id"], moved["entity_id"])
        self.assertNotEqual(evidence["body"]["crs"], moved["body"]["crs"])
        self.assertNotEqual(evidence["identity"], moved["identity"])

    def test_a_body_cannot_name_the_principal(self) -> None:
        with self.assertRaises(Refusal) as caught:
            prepare_stage("evidence", "place-1", _body("evidence", owner="model.survey"), actor="operator.local", grants=_OPERATOR)
        self.assertEqual(caught.exception.message, "A stage record cannot name a principal. The host supplies identity.")

    def test_a_computation_cannot_become_evidence(self) -> None:
        for stage in ("evidence", "admitted_state"):
            with self.assertRaises(Refusal) as caught:
                prepare_stage(
                    stage,
                    "place-1",
                    {"schema": "odsp.computation_result.v1", "record_type": stage, "value": 1},
                    actor="operator.local",
                    grants=_OPERATOR,
                )
            self.assertEqual(caught.exception.code, STAGE_FORBIDDEN)
            self.assertEqual(caught.exception.message, "A computation result cannot be retained as evidence or admitted state.")
        kept = prepare_stage(
            "evidence",
            "place-1",
            {"schema": "odsp.geographic_capture.v1", "record_type": "evidence"},
            actor="operator.local",
            grants=_OPERATOR,
        )
        self.assertEqual(kept["stage"], "evidence")

    def test_a_decision_keeps_citations_and_needs_the_operator_grant(self) -> None:
        result = "sha256:" + "ab" * 32
        verification = "sha256:" + "cd" * 32
        with self.assertRaises(Refusal) as denied:
            prepare_stage(
                "decision",
                "place-1",
                _body("decision", choice="hold"),
                actor="operator.local",
                grants=frozenset({"stage.evidence"}),
                cited_results=[result],
                cited_verifications=[verification],
            )
        self.assertEqual(denied.exception.code, DECISION_FORBIDDEN)
        decided = prepare_stage(
            "decision",
            "place-1",
            _body("decision", choice="hold"),
            actor="operator.local",
            grants=_OPERATOR,
            cited_results=[result],
            cited_verifications=[verification],
        )
        self.assertEqual(decided["cited_results"], [result])
        self.assertEqual(decided["cited_verifications"], [verification])
        self.assertEqual(decided["entity_id"], "place-1")

    def test_a_decision_requires_one_verification_digest(self) -> None:
        result = "sha256:" + "ab" * 32
        verification = "sha256:" + "cd" * 32
        other = "sha256:" + "ef" * 32
        with self.assertRaises(Refusal) as caught:
            prepare_stage(
                "decision",
                "place-1",
                _body("decision", choice="hold"),
                actor="operator.local",
                grants=_OPERATOR,
                cited_results=[result],
                cited_verifications=[],
            )
        self.assertEqual(caught.exception.message, "A decision cites the results and verifications it used.")
        decided = prepare_stage(
            "decision",
            "place-1",
            _body("decision", choice="hold"),
            actor="operator.local",
            grants=_OPERATOR,
            cited_results=[result],
            cited_verifications=[verification],
        )
        self.assertEqual(decided["cited_verifications"], [verification])
        swapped = prepare_stage(
            "decision",
            "place-1",
            _body("decision", choice="hold"),
            actor="operator.local",
            grants=_OPERATOR,
            cited_results=[result],
            cited_verifications=[other],
        )
        self.assertNotEqual(decided["identity"], swapped["identity"])

    def test_observation_bytes_stay_when_a_result_is_retained(self) -> None:
        world = self.world(grants=["capabilities.list"])
        retained = world.store.retain_observation(CAPTURE, operator_id="operator.local")
        before = world.store.read_blob(retained["digest"])
        world.store.retain_result(
            {"schema": "odsp.result.v1", "crs": "EPSG:3857", "value": 1},
            principal_id="model.survey",
        )
        self.assertEqual(world.store.read_blob(retained["digest"]), before)


class CoordinatorInvariantTest(OdspTest):
    def test_a_different_request_does_not_create_a_second_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = Coordinator(SqliteBackend(str(Path(tmp) / "job.sqlite")))
            first = service.submit("measure", _ARGUMENTS, "job-1")
            with self.assertRaises(ValueError) as caught:
                service.submit("other", _ARGUMENTS, "job-1")
            self.assertEqual(str(caught.exception), "idempotency_key_conflict")
            self.assertEqual(int(service.backend.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]), 1)
            self.assertEqual(service.read_job("job-1")["request_digest"], first["request_digest"])
            replay = service.submit("measure", _ARGUMENTS, "job-1")
            self.assertTrue(replay["replayed"])
            self.assertEqual(int(service.backend.execute("SELECT executions FROM jobs").fetchone()[0]), 1)
            self.assertFalse(replay["authorizes_execution"])
            service.close()

    def test_a_published_job_is_not_rewritten_as_lost(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = Coordinator(SqliteBackend(str(Path(tmp) / "job.sqlite")))
            service.submit("measure", _ARGUMENTS, "job-1")
            updates: list[str] = []
            real = service.backend.execute

            def watch(sql: str, params: tuple = ()) -> object:
                if sql.startswith("UPDATE jobs"):
                    updates.append(sql)
                return real(sql, params)

            service.backend.execute = watch  # type: ignore[method-assign]
            refused = service.recover_lost("job-1")
            self.assertEqual(refused["code"], "not_a_lost_intent")
            self.assertEqual(updates, [])
            self.assertEqual(service.read_job("job-1")["status"], "running")
            service.close()

    def test_a_second_exclusive_holder_does_not_insert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            service = Coordinator(SqliteBackend(str(Path(tmp) / "job.sqlite")))
            self.assertTrue(service.hold_exclusive("gauge")["held"])
            inserts: list[str] = []
            real = service.backend.execute

            def watch(sql: str, params: tuple = ()) -> object:
                if sql.startswith("INSERT INTO exclusives"):
                    inserts.append(sql)
                return real(sql, params)

            service.backend.execute = watch  # type: ignore[method-assign]
            second = service.hold_exclusive("gauge")
            self.assertEqual(second["code"], "exclusive_resource_busy")
            self.assertEqual(inserts, [])
            self.assertEqual(int(real("SELECT COUNT(*) FROM exclusives").fetchone()[0]), 1)
            service.close()
