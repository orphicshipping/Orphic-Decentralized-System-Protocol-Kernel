# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout

from odsp.canonical import digest_of
from odsp.capability_map import load_families
from odsp.instruments.logistics_records import read_records
from odsp.operator import main
from odsp.policy import PolicyError, load_policy
from odsp.refusals import (
    ACTUATION_FORBIDDEN,
    CLOSED_SURFACE,
    RELEASE_EVIDENCE,
    RELEASE_GRADE,
    RELEASE_UNSEALED,
    RELEASE_VERIFIER,
    Refusal,
)
from odsp.release import activate, attest, current_grade, manifest_from_body, seal
from odsp.store import JournalError
from odsp.surface import TOOLS
from tests.support import OdspTest, write_policy


def _catalog() -> dict:
    return {
        "schema": "odsp.logistics_fixture.v1",
        "capture_type": "logistics.operational_records",
        "source_identity": "fixture-catalog",
        "subject_class": "asset",
        "selector": {"kind": "catalog"},
        "fixture": {
            "capabilities": {
                "contract": "capability.catalog.v1",
                "executionAuthorized": False,
                "definitions": [{"id": "a", "version": "1"}, {"id": "a", "version": "2"}],
                "implementations": [{"capabilityId": "a", "capabilityVersion": "1"}],
            }
        },
    }


def _body(member: str, *, limits: list[str] | None = None) -> dict:
    return {
        "release_id": "caravan.fixture",
        "scope": "movement.logistics",
        "members": [{"digest": member, "role": "result"}],
        "schema_decisions": [{"subject": "shipment", "value": "resolved"}],
        "identity_decisions": [{"subject": "lot", "value": "UNRESOLVED"}],
        "lineage": [],
        "coverage": {"statement": "one fixture catalog", "gaps": ["live feeds"]},
        "known_limits": ["fixture only"] if limits is None else limits,
        "rights": {"redistribution": "forbidden", "bounds": "internal"},
        "observation_envelope": {
            "reference": member,
            "origin": "fixture-catalog",
            "time": "2026-11-04T00:00:00Z",
            "clock_status": "UNRESOLVED",
            "frame": "UNRESOLVED",
            "calibration": "UNRESOLVED",
            "uncertainty": "UNRESOLVED",
        },
        "unresolved_uncertainty": ["calibration", "clock_status", "frame", "uncertainty"],
        "authorizes_equipment": False,
        "agent_id": "model.should.be.ignored",
        "owner": "payload.owner",
    }


class ReleaseManifestTest(OdspTest):
    def _member(self) -> str:
        world = self.world(grants=["capabilities.list"])
        capture = _catalog()
        result = read_records(
            {
                "instrument_id": "logistics.operational_records@1.0.0",
                "parameters": {"read": "fixture"},
                "capture": capture,
                "input_digest": digest_of(capture),
            }
        )
        return world.store.retain_result(result, principal_id="operator.release")["digest"], world

    def test_one_digest_covers_the_manifest_and_ignores_payload_identity(self) -> None:
        member, world = self._member()
        manifest = manifest_from_body(_body(member), actor="operator.release")
        self.assertEqual(manifest["sealed_by"], "operator.release")
        self.assertNotIn("agent_id", manifest)
        self.assertNotIn("owner", manifest)
        self.assertEqual(manifest["identity_decisions"][0]["value"], "UNRESOLVED")
        self.assertEqual(manifest["observation_envelope"]["reference"], member)
        self.assertEqual(manifest["unresolved_uncertainty"], ["clock_status", "frame", "calibration", "uncertainty"])
        self.assertFalse(manifest["authorizes_equipment"])
        first = seal(world.store, _body(member), actor="operator.release")
        second = seal(world.store, _body(member, limits=["fixture only", "no live feed"]), actor="operator.release")
        self.assertNotEqual(first["digest"], second["digest"])
        self.assertTrue(first["digest"].startswith("sha256:"))
        events = [event for event in world.store.audit_events() if event["tool"] == "operator.release_seal"]
        self.assertTrue(events)

    def test_activation_refuses_an_unsealed_release_and_a_low_grade(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        with self.assertRaises(Refusal) as low:
            activate(
                world.store,
                scope="movement.logistics",
                digest=sealed["digest"],
                minimum_grade="independently_verified",
                actor="operator.release",
            )
        self.assertEqual(low.exception.code, RELEASE_GRADE)
        with self.assertRaises(Refusal) as missing:
            activate(
                world.store,
                scope="movement.logistics",
                digest="sha256:" + "ab" * 32,
                minimum_grade="sealed",
                actor="operator.release",
            )
        self.assertEqual(missing.exception.code, RELEASE_UNSEALED)
        pointer = activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="sealed",
            actor="operator.release",
        )
        self.assertEqual(pointer["digest"], sealed["digest"])
        self.assertEqual(pointer["grade"], "sealed")
        self.assertTrue(pointer["activated_at"])

    def test_independent_verification_is_a_different_principal(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        attested = attest(
            world.store,
            digest=sealed["digest"],
            grade="attested",
            evidence_digest=member,
            actor="operator.release",
        )
        self.assertEqual(attested["grade"], "attested")
        with self.assertRaises(Refusal) as same:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="independently_verified",
                evidence_digest=member,
                actor="operator.release",
            )
        self.assertEqual(same.exception.code, RELEASE_VERIFIER)
        verifier = write_policy(
            world.root,
            "operator.verify",
            ["operator.release_attest", "stage.verification"],
            instruments=["logistics.operational_records@1.0.0"],
        )
        policy = load_policy(verifier)
        identity = world.store.retain_stage(
            "verification",
            "caravan-fixture",
            {
                "schema": "odsp.stage_body.v1",
                "record_type": "verification",
                "note": "separate principal",
                "release_digest": sealed["digest"],
            },
            actor=policy.principal_id,
            grants=policy.grants,
        )["identity"]
        raised = attest(
            world.store,
            digest=sealed["digest"],
            grade="independently_verified",
            evidence_digest=identity,
            actor=policy.principal_id,
        )
        self.assertEqual(raised["grade"], "independently_verified")

    def test_cli_seal_requires_the_grant(self) -> None:
        member, world = self._member()
        path = world.root / "body.json"
        path.write_text(json.dumps(_body(member)), encoding="utf-8")
        denied = write_policy(world.root, "operator.other", ["plan.admit"], instruments=["logistics.operational_records@1.0.0"])
        code = main(
            ["release-seal", "--policy", str(denied), "--evidence-root", str(world.store.root), "--body", str(path)]
        )
        self.assertEqual(code, 2)
        allowed = write_policy(
            world.root,
            "operator.release",
            ["operator.release_seal"],
            instruments=["logistics.operational_records@1.0.0"],
        )
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                ["release-seal", "--policy", str(allowed), "--evidence-root", str(world.store.root), "--body", str(path)]
            )
        self.assertEqual(code, 0)
        self.assertIn("caravan.fixture", out.getvalue())
        with self.assertRaises(PolicyError):
            load_policy(
                write_policy(
                    world.root,
                    "model.survey",
                    ["capabilities.list", "operator.release_seal"],
                    instruments=["logistics.operational_records@1.0.0"],
                )
            )

    def test_members_grades_and_the_pointer_are_digest_scoped(self) -> None:
        member, world = self._member()
        with self.assertRaises(Refusal) as missing:
            seal(world.store, _body("sha256:" + "cd" * 32), actor="operator.release")
        self.assertEqual(missing.exception.code, RELEASE_EVIDENCE)
        self.assertEqual(missing.exception.message, "A release member is not a retained artifact.")
        first = seal(world.store, _body(member), actor="operator.release")
        second = seal(world.store, _body(member, limits=["fixture only", "second"]), actor="operator.release")
        attest(world.store, digest=first["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        self.assertEqual(current_grade(world.store, first["digest"]), "attested")
        self.assertEqual(current_grade(world.store, second["digest"]), "sealed")
        with self.assertRaises(Refusal) as bare:
            attest(world.store, digest=second["digest"], grade="attested", evidence_digest=None, actor="operator.release")
        self.assertEqual(bare.exception.message, "A grade cannot be raised without evidence.")
        activate(
            world.store,
            scope="movement.logistics",
            digest=first["digest"],
            minimum_grade="sealed",
            actor="operator.release",
        )
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], first["digest"])
        with self.assertRaises(Refusal) as other_scope:
            activate(
                world.store,
                scope="market.risk",
                digest=first["digest"],
                minimum_grade="sealed",
                actor="operator.release",
            )
        self.assertEqual(other_scope.exception.code, RELEASE_UNSEALED)
        self.assertIsNone(world.store.active_release("market.risk"))

    def test_independent_verification_needs_that_principals_record(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        attest(world.store, digest=sealed["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        verifier = load_policy(
            write_policy(
                world.root,
                "operator.verify",
                ["operator.release_attest", "stage.verification"],
                instruments=["logistics.operational_records@1.0.0"],
            )
        )
        identity = world.store.retain_stage(
            "verification",
            "caravan-fixture",
            {
                "schema": "odsp.stage_body.v1",
                "record_type": "verification",
                "note": "separate principal",
                "release_digest": sealed["digest"],
            },
            actor=verifier.principal_id,
            grants=verifier.grants,
        )["identity"]
        with self.assertRaises(Refusal) as skipped:
            attest(
                world.store,
                digest=seal(world.store, _body(member, limits=["other digest"]), actor="operator.release")["digest"],
                grade="independently_verified",
                evidence_digest=identity,
                actor=verifier.principal_id,
            )
        self.assertEqual(skipped.exception.message, "A grade is raised one step at a time.")
        with self.assertRaises(Refusal) as unrecorded:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="independently_verified",
                evidence_digest=member,
                actor=verifier.principal_id,
            )
        self.assertEqual(
            unrecorded.exception.message,
            "Independent verification needs that principal's verification record.",
        )
        raised = attest(
            world.store,
            digest=sealed["digest"],
            grade="independently_verified",
            evidence_digest=identity,
            actor=verifier.principal_id,
        )
        self.assertEqual(raised["grade"], "independently_verified")

    def test_cli_attest_and_activate_require_their_grants(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        seal_only = write_policy(
            world.root,
            "operator.release",
            ["operator.release_seal"],
            instruments=["logistics.operational_records@1.0.0"],
        )
        err = io.StringIO()
        with redirect_stderr(err):
            denied_attest = main(
                [
                    "release-attest",
                    "--policy",
                    str(seal_only),
                    "--evidence-root",
                    str(world.store.root),
                    "--digest",
                    sealed["digest"],
                    "--grade",
                    "attested",
                    "--evidence",
                    member,
                ]
            )
        self.assertEqual(denied_attest, 2)
        self.assertIn("cannot attest a release", err.getvalue())
        self.assertEqual(current_grade(world.store, sealed["digest"]), "sealed")
        err = io.StringIO()
        with redirect_stderr(err):
            denied_activate = main(
                [
                    "release-activate",
                    "--policy",
                    str(seal_only),
                    "--evidence-root",
                    str(world.store.root),
                    "--scope",
                    "movement.logistics",
                    "--digest",
                    sealed["digest"],
                    "--minimum-grade",
                    "sealed",
                ]
            )
        self.assertEqual(denied_activate, 2)
        self.assertIn("cannot activate a release", err.getvalue())
        self.assertIsNone(world.store.active_release("movement.logistics"))

    def test_the_envelope_is_required_and_a_release_confers_no_equipment_authority(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        self.assertFalse(sealed["authorizes_equipment"])
        stored = world.store.get_release(sealed["digest"])
        assert stored is not None
        self.assertFalse(stored["manifest"]["authorizes_equipment"])
        self.assertNotIn("authorizes_execution", stored["manifest"])
        changed = _body(member)
        changed["observation_envelope"]["uncertainty"] = "stated in the fixture"
        changed["unresolved_uncertainty"] = ["calibration", "clock_status", "frame"]
        other = seal(world.store, changed, actor="operator.release")
        self.assertNotEqual(sealed["digest"], other["digest"])
        missing = _body(member)
        missing["observation_envelope"]["reference"] = "sha256:" + "ef" * 32
        with self.assertRaises(Refusal) as unreferenced:
            seal(world.store, missing, actor="operator.release")
        self.assertEqual(unreferenced.exception.code, RELEASE_EVIDENCE)
        self.assertEqual(unreferenced.exception.message, "The observation envelope must reference a release member.")
        armed = _body(member)
        armed["authorizes_equipment"] = True
        with self.assertRaises(Refusal) as equipment:
            seal(world.store, armed, actor="operator.release")
        self.assertEqual(equipment.exception.code, ACTUATION_FORBIDDEN)
        omitted = _body(member)
        del omitted["unresolved_uncertainty"]
        with self.assertRaises(Refusal) as unnamed:
            manifest_from_body(omitted, actor="operator.release")
        self.assertEqual(unnamed.exception.message, "A release manifest is missing a required field.")
        wrong = _body(member)
        wrong["unresolved_uncertainty"] = ["clock_status"]
        with self.assertRaises(Refusal) as mismatch:
            manifest_from_body(wrong, actor="operator.release")
        self.assertEqual(mismatch.exception.message, "unresolved_uncertainty must name the UNRESOLVED envelope fields.")

    def test_the_model_surface_cannot_seal(self) -> None:
        world = self.world(grants=["capabilities.list"])
        for name in ("release_seal", "release_attest", "release_activate"):
            self.assertNotIn(name, TOOLS)
            with self.assertRaises(Refusal) as refused:
                world.facade.call(name, {})
            self.assertEqual(refused.exception.code, CLOSED_SURFACE)
        families = load_families()
        by_id = {item["id"]: item["status"] for family in families["families"] for item in family["capabilities"]}
        self.assertEqual(by_id["firm.release"], "IMPLEMENTED-LOCAL")

    def test_reseal_reports_the_grade_the_release_holds(self) -> None:
        member, world = self._member()
        first = seal(world.store, _body(member), actor="operator.release")
        attest(world.store, digest=first["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        before = len([event for event in world.store.audit_events() if event["tool"] == "operator.release_seal"])
        with self.assertRaises(Refusal) as again:
            seal(world.store, _body(member), actor="operator.release")
        self.assertEqual(again.exception.code, "release_already_sealed")
        self.assertEqual(again.exception.message, "That release is already sealed.")
        self.assertEqual(current_grade(world.store, first["digest"]), "attested")
        self.assertEqual(
            len([event for event in world.store.audit_events() if event["tool"] == "operator.release_seal"]),
            before,
        )

    def test_a_non_finite_manifest_is_a_refusal(self) -> None:
        member, world = self._member()
        body = _body(member)
        body["coverage"]["statement"] = float("nan")
        with self.assertRaises(Refusal) as caught:
            seal(world.store, body, actor="operator.release")
        self.assertEqual(caught.exception.code, "invalid_argument")
        self.assertEqual(int(world.store._db.execute("SELECT COUNT(*) FROM releases").fetchone()[0]), 0)

    def test_attestation_evidence_must_be_retained_and_the_sealer_cannot_verify(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        missing = "sha256:" + "ab" * 32
        with self.assertRaises(Refusal) as unretained:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="attested",
                evidence_digest=missing,
                actor="operator.release",
            )
        self.assertEqual(unretained.exception.message, "Attestation evidence is not retained.")
        self.assertEqual(current_grade(world.store, sealed["digest"]), "sealed")
        self.assertFalse(any(event["tool"] == "operator.release_attest" for event in world.store.audit_events()))
        attest(world.store, digest=sealed["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        own = world.store.retain_stage(
            "verification",
            "caravan-fixture",
            {
                "schema": "odsp.stage_body.v1",
                "record_type": "verification",
                "release_digest": sealed["digest"],
            },
            actor="operator.release",
            grants=frozenset({"stage.verification", "operator.release_attest"}),
        )["identity"]
        with self.assertRaises(Refusal) as same:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="independently_verified",
                evidence_digest=own,
                actor="operator.release",
            )
        self.assertEqual(same.exception.code, RELEASE_VERIFIER)
        self.assertEqual(current_grade(world.store, sealed["digest"]), "attested")

    def test_independent_verification_must_name_this_release_digest(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        attest(world.store, digest=sealed["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        verifier = load_policy(
            write_policy(
                world.root,
                "operator.verify",
                ["operator.release_attest", "stage.verification"],
                instruments=["logistics.operational_records@1.0.0"],
            )
        )
        other = "sha256:" + "11" * 32
        identity = world.store.retain_stage(
            "verification",
            "caravan-fixture",
            {
                "schema": "odsp.stage_body.v1",
                "record_type": "verification",
                "release_digest": other,
            },
            actor=verifier.principal_id,
            grants=verifier.grants,
        )["identity"]
        with self.assertRaises(Refusal) as caught:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="independently_verified",
                evidence_digest=identity,
                actor=verifier.principal_id,
            )
        self.assertEqual(caught.exception.message, "Independent verification must name this release digest.")
        self.assertEqual(current_grade(world.store, sealed["digest"]), "attested")

    def test_a_release_grade_cannot_be_recorded_twice(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        with self.assertRaises(Exception):
            world.store.put_release_grade(
                digest=sealed["digest"],
                grade="sealed",
                principal_id="operator.release",
                evidence_digest=None,
            )
        self.assertEqual(len(world.store.release_grade_rows(sealed["digest"])), 1)

    def test_verification_stage_must_be_that_actor_and_kind(self) -> None:
        member, world = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        attest(world.store, digest=sealed["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        verifier = load_policy(
            write_policy(
                world.root,
                "operator.verify",
                ["operator.release_attest", "stage.verification", "stage.result"],
                instruments=["logistics.operational_records@1.0.0"],
            )
        )
        other = load_policy(
            write_policy(
                world.root,
                "operator.other",
                ["stage.verification"],
                instruments=["logistics.operational_records@1.0.0"],
            )
        )
        foreign = world.store.retain_stage(
            "verification",
            "caravan-fixture",
            {
                "schema": "odsp.stage_body.v1",
                "record_type": "verification",
                "release_digest": sealed["digest"],
            },
            actor=other.principal_id,
            grants=other.grants,
        )["identity"]
        with self.assertRaises(Refusal) as wrong_actor:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="independently_verified",
                evidence_digest=foreign,
                actor=verifier.principal_id,
            )
        self.assertEqual(
            wrong_actor.exception.message,
            "Independent verification needs that principal's verification record.",
        )
        result_stage = world.store.retain_stage(
            "result",
            "caravan-fixture",
            {"schema": "odsp.stage_body.v1", "record_type": "result", "release_digest": sealed["digest"]},
            actor=verifier.principal_id,
            grants=verifier.grants,
        )["identity"]
        with self.assertRaises(Refusal) as wrong_kind:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="independently_verified",
                evidence_digest=result_stage,
                actor=verifier.principal_id,
            )
        self.assertEqual(
            wrong_kind.exception.message,
            "Independent verification needs that principal's verification record.",
        )
        self.assertEqual(current_grade(world.store, sealed["digest"]), "attested")

    def test_seal_attest_and_activate_roll_back_with_the_journal(self) -> None:
        member, world = self._member()
        body = _body(member)

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        original = world.store._append_jsonl
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                seal(world.store, body, actor="operator.release")
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(int(world.store._db.execute("SELECT COUNT(*) FROM releases").fetchone()[0]), 0)
        self.assertFalse(any(event["tool"] == "operator.release_seal" for event in world.store.audit_events()))

        sealed = seal(world.store, body, actor="operator.release")
        world.store._db.execute(
            "CREATE TRIGGER deny_grade BEFORE INSERT ON release_grades BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                attest(
                    world.store,
                    digest=sealed["digest"],
                    grade="attested",
                    evidence_digest=member,
                    actor="operator.release",
                )
        finally:
            world.store._db.execute("DROP TRIGGER deny_grade")
        self.assertEqual(current_grade(world.store, sealed["digest"]), "sealed")
        self.assertFalse(any(event["tool"] == "operator.release_attest" for event in world.store.audit_events()))

        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                activate(
                    world.store,
                    scope="movement.logistics",
                    digest=sealed["digest"],
                    minimum_grade="sealed",
                    actor="operator.release",
                )
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertIsNone(world.store.active_release("movement.logistics"))
        self.assertFalse(any(event["tool"] == "operator.release_activate" for event in world.store.audit_events()))

    def test_seal_attest_and_activate_fail_when_the_other_commit_comes_first(self) -> None:
        member, world = self._member()
        body = _body(member)

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        world.store._db.execute(
            "CREATE TRIGGER deny_release BEFORE INSERT ON releases BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                seal(world.store, body, actor="operator.release")
        finally:
            world.store._db.execute("DROP TRIGGER deny_release")
        self.assertEqual(int(world.store._db.execute("SELECT COUNT(*) FROM releases").fetchone()[0]), 0)
        self.assertFalse(any(event["tool"] == "operator.release_seal" for event in world.store.audit_events()))

        sealed = seal(world.store, body, actor="operator.release")
        original = world.store._append_jsonl
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(Exception):
                attest(
                    world.store,
                    digest=sealed["digest"],
                    grade="attested",
                    evidence_digest=member,
                    actor="operator.release",
                )
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(current_grade(world.store, sealed["digest"]), "sealed")
        self.assertFalse(any(event["tool"] == "operator.release_attest" for event in world.store.audit_events()))

        world.store._db.execute(
            "CREATE TRIGGER deny_pointer BEFORE INSERT ON release_activation BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                activate(
                    world.store,
                    scope="movement.logistics",
                    digest=sealed["digest"],
                    minimum_grade="sealed",
                    actor="operator.release",
                )
        finally:
            world.store._db.execute("DROP TRIGGER deny_pointer")
        self.assertIsNone(world.store.active_release("movement.logistics"))
        self.assertFalse(any(event["tool"] == "operator.release_activate" for event in world.store.audit_events()))
