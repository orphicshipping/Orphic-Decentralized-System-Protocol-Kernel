# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
from contextlib import redirect_stderr

from odsp.mcp_server import _dispatch, tool_descriptors
from odsp.operator import main
from odsp.refusals import RELEASE_ACTIVE, RELEASE_EVIDENCE, RELEASE_GRADE, RELEASE_STALE, RELEASE_UNSEALED, Refusal
from odsp.release import activate, affected_digests, recall, seal, supersede
from odsp.surface import READ_TOOLS, TOOLS
from tests.support import CAPTURE, OdspTest, write_policy
from tests.test_release import _body, _catalog
from odsp.canonical import digest_of
from odsp.instruments.logistics_records import read_records


_STAMP = ("release_id", "digest", "grade", "activated_at")


class ReleaseServeTest(OdspTest):
    def _member(self):
        world = self.world()
        capture = _catalog()
        result = read_records(
            {
                "instrument_id": "logistics.operational_records@1.0.0",
                "parameters": {"read": "fixture"},
                "capture": capture,
                "input_digest": digest_of(capture),
            }
        )
        digest = world.store.retain_result(result, principal_id="operator.release")["digest"]
        return world, digest

    def _activate(self):
        world, member = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="sealed",
            actor="operator.release",
        )
        evidence = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        left = world.store.retain_result(
            {"schema": "odsp.result.v1", "stations": [{"station_id": "A", "covariance_m2": [[1, 0, 0], [0, 0, 0], [0, 0, 0]]}]},
            principal_id=world.facade.policy.principal_id,
        )["digest"]
        right = world.store.retain_result(
            {"schema": "odsp.result.v1", "stations": [{"station_id": "A", "covariance_m2": [[2, 0, 0], [0, 0, 0], [0, 0, 0]]}]},
            principal_id=world.facade.policy.principal_id,
        )["digest"]
        review = world.facade.call("review_request", {"subject_id": evidence, "note": "hold"})
        mode, created = world.store.claim_run(
            attempt_key="serve-1",
            plan_digest=evidence,
            principal_id=world.facade.policy.principal_id,
        )
        self.assertEqual(mode, "execute")
        self.assertTrue(
            world.store.finish_run(
                attempt_key="serve-1",
                created_at=created,
                status="succeeded",
                result_digest=left,
                detail={"status": "succeeded"},
            )
        )
        return world, member, sealed, evidence, left, right, review

    def test_every_read_tool_carries_the_release_stamp(self) -> None:
        world, _member, sealed, evidence, left, right, review = self._activate()
        calls = {
            "capabilities_list": {},
            "evidence_list": {},
            "evidence_get": {"evidence_id": evidence},
            "capture_inspect": {"evidence_id": evidence},
            "artifact_read": {},
            "observe": {"evidence_id": evidence},
            "run_get": {"attempt_key": "serve-1"},
            "compare": {"left_id": left, "right_id": right},
            "review_status": {"review_id": review["review_id"]},
        }
        self.assertEqual(set(calls), set(READ_TOOLS))
        for name, arguments in calls.items():
            arguments = {**arguments, "session": "reader-a"}
            body = world.facade.call(name, arguments)
            for field in _STAMP:
                self.assertIn(field, body, name)
            self.assertEqual(body["digest"], sealed["digest"])
            self.assertFalse(body.get("authorizes_equipment", False))
        dispatched = _dispatch(
            world.facade,
            tool_descriptors(),
            {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "capabilities_list", "arguments": {"session": "reader-b"}}},
        )
        assert dispatched is not None
        stamped = dispatched["result"]["structuredContent"]
        for field in _STAMP:
            self.assertIn(field, stamped)

    def test_supersede_uses_the_provenance_graph_and_does_not_upgrade_a_session(self) -> None:
        world, member, sealed, *_rest = self._activate()
        world.facade.call("capabilities_list", {"session": "reader-a"})
        world.store.record_release_retrieval(principal_id="holder.member", session_id="member-session", digest=member)
        world.store.pin_release_session(
            session_id="member-session",
            principal_id="holder.member",
            digest=member,
            release_id="member",
            grade="sealed",
            activated_at="2026-11-04T00:00:00Z",
        )
        world.store.record_release_retrieval(principal_id="holder.other", session_id="other-session", digest="sha256:" + "11" * 32)
        nxt = _body(member, limits=["successor"])
        nxt["predecessor"] = sealed["digest"]
        successor = seal(world.store, nxt, actor="operator.release")
        moved = supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        self.assertEqual(moved["predecessor"], sealed["digest"])
        self.assertFalse(moved["authorizes_equipment"])
        holders = {(row["principal_id"], row["session_id"]) for row in world.store.release_notices()}
        self.assertIn(("holder.member", "member-session"), holders)
        self.assertNotIn(("holder.other", "other-session"), holders)
        self.assertEqual(world.store.release_session("reader-a")["status"], "stale")
        with self.assertRaises(Refusal) as stale:
            world.facade.call("capabilities_list", {"session": "reader-a"})
        self.assertEqual(stale.exception.code, RELEASE_STALE)
        self.assertEqual(stale.exception.envelope["successor"], successor["digest"])
        with self.assertRaises(Refusal) as omitted:
            world.facade.call("capabilities_list", {})
        self.assertEqual(omitted.exception.code, RELEASE_STALE)
        with self.assertRaises(Refusal) as renamed:
            world.facade.call("capabilities_list", {"session": "reader-c"})
        self.assertEqual(renamed.exception.code, RELEASE_STALE)
        other = self.world("model.reader", grants=["capabilities.list"], store=world.store, root=world.root)
        fresh = other.facade.call("capabilities_list", {"session": "reader-c"})
        self.assertEqual(fresh["digest"], successor["digest"])
        denied = write_policy(world.root, "operator.other", ["plan.admit"])
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(
            [
                "release-supersede",
                "--policy",
                str(denied),
                "--evidence-root",
                str(world.store.root),
                "--scope",
                "movement.logistics",
                "--digest",
                successor["digest"],
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("cannot supersede a release", err.getvalue())
        self.assertNotIn("release_supersede", TOOLS)

    def test_recall_deactivates_and_leaves_the_session_stale(self) -> None:
        world, _member, _sealed, *_rest = self._activate()
        world.facade.call("capabilities_list", {"session": "reader-a"})
        recalled = recall(world.store, scope="movement.logistics", actor="operator.release")
        self.assertIsNone(recalled["successor"])
        self.assertFalse(recalled["authorizes_equipment"])
        self.assertIsNone(world.store.active_release("movement.logistics"))
        with self.assertRaises(Refusal) as stale:
            world.facade.call("capabilities_list", {"session": "reader-a"})
        self.assertEqual(stale.exception.code, RELEASE_STALE)
        self.assertIsNone(stale.exception.envelope["successor"])
        quiet_principal = self.world("model.reader", grants=["capabilities.list"], store=world.store, root=world.root)
        quiet = quiet_principal.facade.call("capabilities_list", {})
        self.assertNotIn("release_id", quiet)
        recall_audit = [event for event in world.store.audit_events() if event["detail"].get("phase") == "recall"]
        self.assertEqual(recall_audit[-1]["tool"], "operator.release_recall")
        with self.assertRaises(Refusal) as again:
            activate(
                world.store,
                scope="movement.logistics",
                digest=recalled["digest"],
                minimum_grade="sealed",
                actor="operator.release",
            )
        self.assertEqual(again.exception.code, RELEASE_ACTIVE)

    def test_activation_replace_and_supersede_guards(self) -> None:
        world, member, sealed, *_rest = self._activate()
        nxt = _body(member, limits=["successor"])
        nxt["predecessor"] = sealed["digest"]
        successor = seal(world.store, nxt, actor="operator.release")
        with self.assertRaises(Refusal) as replaced:
            activate(
                world.store,
                scope="movement.logistics",
                digest=successor["digest"],
                minimum_grade="sealed",
                actor="operator.release",
            )
        self.assertEqual(replaced.exception.code, RELEASE_ACTIVE)
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        wrong_scope = _body(member, limits=["other scope"])
        wrong_scope["scope"] = "market.risk"
        wrong_scope["release_id"] = "other.fixture"
        wrong_scope["predecessor"] = sealed["digest"]
        other = seal(world.store, wrong_scope, actor="operator.release")
        with self.assertRaises(Refusal) as scope:
            supersede(world.store, scope="movement.logistics", digest=other["digest"], actor="operator.release")
        self.assertEqual(scope.exception.code, RELEASE_UNSEALED)
        bare = _body(member, limits=["no predecessor"])
        bare_sealed = seal(world.store, bare, actor="operator.release")
        with self.assertRaises(Refusal) as predecessor:
            supersede(world.store, scope="movement.logistics", digest=bare_sealed["digest"], actor="operator.release")
        self.assertEqual(predecessor.exception.code, RELEASE_EVIDENCE)
        low = dict(nxt)
        # successor is sealed, active minimum is sealed, so raise the pointer's minimum by activating... 
        # The active release minimum is sealed. A sealed successor meets it.
        # Force a higher minimum on the active row and keep the successor at sealed.
        world.store._db.execute(
            "UPDATE release_activation SET minimum_grade = 'attested' WHERE scope = 'movement.logistics'"
        )
        with self.assertRaises(Refusal) as grade:
            supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        self.assertEqual(grade.exception.code, RELEASE_GRADE)

    def test_an_active_session_for_another_digest_is_not_upgraded(self) -> None:
        world, _member, sealed, *_rest = self._activate()
        world.store.pin_release_session(
            session_id="pinned-old",
            principal_id=world.facade.policy.principal_id,
            digest="sha256:" + "22" * 32,
            release_id="old",
            grade="sealed",
            activated_at="2026-11-04T00:00:00Z",
        )
        with self.assertRaises(Refusal) as mismatch:
            world.facade.call("capabilities_list", {"session": "pinned-old"})
        self.assertEqual(mismatch.exception.code, RELEASE_STALE)
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])

    def test_lineage_leaves_an_unconnected_member_out_of_the_affected_set(self) -> None:
        world, member = self._member()
        other = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        body = _body(member)
        body["members"] = [
            {"digest": member, "role": "result"},
            {"digest": other, "role": "evidence"},
        ]
        body["lineage"] = [{"identity": member, "inputs": []}]
        sealed = seal(world.store, body, actor="operator.release")
        found = affected_digests(world.store.get_release(sealed["digest"])["manifest"], sealed["digest"])
        self.assertIn(member, found)
        self.assertNotIn(other, found)
