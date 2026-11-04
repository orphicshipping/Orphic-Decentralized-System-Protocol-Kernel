# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.mcp_server import _dispatch, tool_descriptors
from odsp.operator import main
from odsp.refusals import RELEASE_STALE, Refusal
from odsp.release import activate, recall, seal, supersede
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
        fresh = world.facade.call("capabilities_list", {"session": "reader-c"})
        self.assertEqual(fresh["digest"], successor["digest"])
        denied = write_policy(world.root, "operator.other", ["plan.admit"])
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
        quiet = world.facade.call("capabilities_list", {})
        self.assertNotIn("release_id", quiet)
