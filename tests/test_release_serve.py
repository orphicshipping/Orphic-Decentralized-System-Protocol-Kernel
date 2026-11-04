# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
import json
import sqlite3
from contextlib import redirect_stderr, redirect_stdout

import odsp.facade as facade_mod
import odsp.release as release_mod
from odsp.mcp_server import _dispatch, tool_descriptors
from odsp.operator import main
from odsp.refusals import (
    RELEASE_ACTIVE,
    RELEASE_EVIDENCE,
    RELEASE_GRADE,
    RELEASE_STALE,
    RELEASE_UNBOUND,
    RELEASE_UNSEALED,
    Refusal,
)
from odsp.release import activate, affected_digests, attest, clear_stale_principal, recall, refuse_if_stale, seal, supersede
from odsp.policy import load_policy
from odsp.store import JournalError, Store, is_sqlite_busy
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

    def _successor(self, world, member: str, sealed: dict):
        nxt = _body(member, limits=["successor"])
        nxt["predecessor"] = sealed["digest"]
        return seal(world.store, nxt, actor="operator.release")

    def test_a_session_is_bound_to_the_authenticated_principal(self) -> None:
        world, member, sealed, *_rest = self._activate()
        world.facade.call("capabilities_list", {"session": "reader-a"})
        successor = self._successor(world, member, sealed)
        supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        reader = self.world("model.reader", grants=["capabilities.list"], store=world.store, root=world.root)
        fresh = reader.facade.call("capabilities_list", {"session": "reader-b"})
        self.assertEqual(fresh["digest"], successor["digest"])
        with self.assertRaises(Refusal) as stolen:
            world.facade.call("capabilities_list", {"session": "reader-b"})
        self.assertEqual(stolen.exception.code, RELEASE_UNBOUND)
        self.assertEqual(stolen.exception.message, "This session is not bound to the authenticated principal.")
        self.assertEqual(world.store.release_session("reader-b")["principal_id"], "model.reader")
        borrowed = world.store._db.execute(
            "SELECT COUNT(*) FROM release_retrievals WHERE principal_id = ? AND session_id = ?",
            (world.facade.policy.principal_id, "reader-b"),
        ).fetchone()[0]
        self.assertEqual(int(borrowed), 0)
        with self.assertRaises(Refusal) as direct:
            refuse_if_stale(world.store, "reader-b", world.facade.policy.principal_id)
        self.assertEqual(direct.exception.code, RELEASE_UNBOUND)
        self.assertEqual(direct.exception.message, "This session is not bound to the authenticated principal.")
        quiet = self.world("model.quiet", grants=["capabilities.list"], store=world.store, root=world.root)
        with self.assertRaises(Refusal) as unbound:
            refuse_if_stale(world.store, "reader-b", quiet.facade.policy.principal_id)
        self.assertEqual(unbound.exception.code, RELEASE_UNBOUND)
        self.assertEqual(unbound.exception.message, "This session is not bound to the authenticated principal.")
        original = facade_mod.refuse_if_stale
        facade_mod.refuse_if_stale = lambda *_args, **_kwargs: None
        try:
            with self.assertRaises(Refusal) as on_read:
                quiet.facade.call("capabilities_list", {"session": "reader-b"})
        finally:
            facade_mod.refuse_if_stale = original
        self.assertEqual(on_read.exception.code, RELEASE_UNBOUND)
        self.assertEqual(on_read.exception.message, "This session is not bound to the authenticated principal.")
        own = quiet.facade.call("capabilities_list", {"session": "reader-quiet"})
        self.assertEqual(own["digest"], successor["digest"])

    def test_reactivation_cannot_lower_the_grade_or_rewrite_the_pointer(self) -> None:
        world, member = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        attest(world.store, digest=sealed["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        first = activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="attested",
            actor="operator.release",
        )
        audits = [event for event in world.store.audit_events() if event["tool"] == "operator.release_activate"]
        with self.assertRaises(Refusal) as lowered:
            activate(
                world.store,
                scope="movement.logistics",
                digest=sealed["digest"],
                minimum_grade="sealed",
                actor="operator.release",
            )
        self.assertEqual(lowered.exception.code, RELEASE_GRADE)
        self.assertEqual(lowered.exception.message, "Activation cannot lower the minimum grade.")
        pointer = world.store.active_release("movement.logistics")
        assert pointer is not None
        self.assertEqual(pointer["minimum_grade"], "attested")
        self.assertEqual(pointer["activated_at"], first["activated_at"])
        again = activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="attested",
            actor="operator.release",
        )
        self.assertEqual(again["activated_at"], first["activated_at"])
        self.assertEqual(
            [event for event in world.store.audit_events() if event["tool"] == "operator.release_activate"],
            audits,
        )
        with self.assertRaises(Refusal) as rewritten:
            activate(
                world.store,
                scope="movement.logistics",
                digest=sealed["digest"],
                minimum_grade="independently_verified",
                actor="operator.release",
            )
        self.assertEqual(rewritten.exception.code, RELEASE_GRADE)
        self.assertEqual(world.store.active_release("movement.logistics")["minimum_grade"], "attested")
        other_world, other_member = self._member()
        other = seal(other_world.store, _body(other_member), actor="operator.release")
        attest(
            other_world.store,
            digest=other["digest"],
            grade="attested",
            evidence_digest=other_member,
            actor="operator.release",
        )
        held_low = activate(
            other_world.store,
            scope="movement.logistics",
            digest=other["digest"],
            minimum_grade="sealed",
            actor="operator.release",
        )
        with self.assertRaises(Refusal) as raised:
            activate(
                other_world.store,
                scope="movement.logistics",
                digest=other["digest"],
                minimum_grade="attested",
                actor="operator.release",
            )
        self.assertEqual(raised.exception.code, RELEASE_ACTIVE)
        self.assertEqual(raised.exception.message, "The active release is not re-activated.")
        self.assertEqual(other_world.store.active_release("movement.logistics")["minimum_grade"], "sealed")
        self.assertEqual(other_world.store.active_release("movement.logistics")["activated_at"], held_low["activated_at"])

    def test_a_superseded_release_is_not_activated_again(self) -> None:
        world, member, sealed, *_rest = self._activate()
        successor = self._successor(world, member, sealed)
        supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        with self.assertRaises(Refusal) as replaced:
            activate(
                world.store,
                scope="movement.logistics",
                digest=sealed["digest"],
                minimum_grade="sealed",
                actor="operator.release",
            )
        self.assertEqual(replaced.exception.code, RELEASE_ACTIVE)
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], successor["digest"])
        self.assertEqual(world.store.release_closed(sealed["digest"]), "superseded")
        recall(world.store, scope="movement.logistics", actor="operator.release")
        with self.assertRaises(Refusal) as closed:
            activate(
                world.store,
                scope="movement.logistics",
                digest=sealed["digest"],
                minimum_grade="sealed",
                actor="operator.release",
            )
        self.assertEqual(closed.exception.code, RELEASE_ACTIVE)
        self.assertEqual(closed.exception.message, "A recalled or superseded release cannot be activated.")
        self.assertIsNone(world.store.active_release("movement.logistics"))

    def test_supersede_writes_a_notify_audit_and_recall_marks_affected_releases(self) -> None:
        world, member = self._member()
        other = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        body = _body(member)
        body["members"] = [
            {"digest": member, "role": "result"},
            {"digest": other, "role": "evidence"},
        ]
        body["lineage"] = [{"identity": member, "inputs": []}]
        sealed = seal(world.store, body, actor="operator.release")
        activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="sealed",
            actor="operator.release",
        )
        world.store.record_release_retrieval(principal_id="holder.result", session_id="result-session", digest=member)
        world.store.record_release_retrieval(principal_id="holder.evidence", session_id="evidence-session", digest=other)
        nxt = _body(member, limits=["successor"])
        nxt["predecessor"] = sealed["digest"]
        nxt["members"] = body["members"]
        nxt["lineage"] = body["lineage"]
        successor = seal(world.store, nxt, actor="operator.release")
        supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        notify = [event for event in world.store.audit_events() if event["tool"] == "operator.release_notify"]
        self.assertTrue(notify)
        self.assertEqual(notify[-1]["detail"]["phase"], "supersede")
        recalled = recall(world.store, scope="movement.logistics", actor="operator.release")
        self.assertEqual(world.store.release_closed(recalled["digest"]), "recalled")
        noticed = {row["digest"] for row in world.store.release_notices() if row["kind"] == "recall"}
        self.assertIn(member, noticed)
        self.assertNotIn(other, noticed)

    def test_recall_needs_its_own_grant_and_a_stale_principal_is_cleared_by_the_operator(self) -> None:
        world, member, sealed, *_rest = self._activate()
        world.facade.call("capabilities_list", {"session": "reader-a"})
        successor = self._successor(world, member, sealed)
        supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        reader = self.world("model.reader", grants=["capabilities.list"], store=world.store, root=world.root)
        reader.facade.call("capabilities_list", {"session": "reader-b"})
        denied_recall = write_policy(world.root, "operator.other", ["operator.release_supersede"])
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(
                [
                    "release-recall",
                    "--policy",
                    str(denied_recall),
                    "--evidence-root",
                    str(world.store.root),
                    "--scope",
                    "movement.logistics",
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("cannot recall a release", err.getvalue())
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], successor["digest"])
        self.assertNotIn("operator.release_recall", TOOLS.values())
        denied_clear = write_policy(world.root, "operator.clear", ["operator.release_supersede"])
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(
                [
                    "release-session-clear",
                    "--policy",
                    str(denied_clear),
                    "--evidence-root",
                    str(world.store.root),
                    "--principal",
                    world.facade.policy.principal_id,
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("cannot clear a stale release pin", err.getvalue())
        self.assertEqual(world.store.release_session("reader-a")["status"], "stale")
        allowed_clear = write_policy(world.root, "operator.clear", ["operator.release_session_clear"])
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "release-session-clear",
                    "--policy",
                    str(allowed_clear),
                    "--evidence-root",
                    str(world.store.root),
                    "--principal",
                    world.facade.policy.principal_id,
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn(world.facade.policy.principal_id, out.getvalue())
        self.assertIsNone(world.store.release_session("reader-a"))
        self.assertEqual(world.store.release_session("reader-b")["status"], "active")
        self.assertTrue(
            any(event["tool"] == "operator.release_session_clear" for event in world.store.audit_events())
        )
        restored = world.facade.call("capabilities_list", {"session": "reader-d"})
        self.assertEqual(restored["digest"], successor["digest"])
        allowed_recall = write_policy(world.root, "operator.recall", ["operator.release_recall"])
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(
                [
                    "release-recall",
                    "--policy",
                    str(allowed_recall),
                    "--evidence-root",
                    str(world.store.root),
                    "--scope",
                    "movement.logistics",
                ]
            )
        self.assertEqual(code, 0)
        self.assertIn(successor["digest"], out.getvalue())
        self.assertIsNone(world.store.active_release("movement.logistics"))

    def test_activation_rechecks_preconditions_inside_the_write(self) -> None:
        world, member, sealed, *_rest = self._activate()
        second = seal(world.store, _body(member, limits=["second release"]), actor="operator.release")
        real_active = world.store.active_release
        calls = {"n": 0}

        def hide_then_show(scope: str):
            calls["n"] += 1
            if calls["n"] == 1:
                return None
            return real_active(scope)

        world.store.active_release = hide_then_show  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                activate(
                    world.store,
                    scope="movement.logistics",
                    digest=second["digest"],
                    minimum_grade="sealed",
                    actor="operator.release",
                )
        finally:
            world.store.active_release = real_active  # type: ignore[method-assign]
        self.assertEqual(raced.exception.code, RELEASE_ACTIVE)
        self.assertEqual(real_active("movement.logistics")["digest"], sealed["digest"])

        clean, other_member = self._member()
        fresh = seal(clean.store, _body(other_member, limits=["closed during write"]), actor="operator.release")
        real_closed = clean.store.release_closed
        closed_calls = {"n": 0}

        def open_then_closed(digest: str):
            closed_calls["n"] += 1
            if closed_calls["n"] == 1:
                return None
            return "superseded"

        clean.store.release_closed = open_then_closed  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as closed:
                activate(
                    clean.store,
                    scope="movement.logistics",
                    digest=fresh["digest"],
                    minimum_grade="sealed",
                    actor="operator.release",
                )
        finally:
            clean.store.release_closed = real_closed  # type: ignore[method-assign]
        self.assertEqual(closed.exception.code, RELEASE_ACTIVE)
        self.assertGreaterEqual(closed_calls["n"], 2)
        self.assertIsNone(clean.store.active_release("movement.logistics"))

        pending_world, pending_member = self._member()
        pending = seal(pending_world.store, _body(pending_member, limits=["grade during write"]), actor="operator.release")
        real_grade = release_mod.current_grade
        grade_calls = {"n": 0}

        def high_then_low(store, digest: str):
            grade_calls["n"] += 1
            if grade_calls["n"] == 1:
                return "attested"
            return real_grade(store, digest)

        release_mod.current_grade = high_then_low
        try:
            with self.assertRaises(Refusal) as grade:
                activate(
                    pending_world.store,
                    scope="movement.logistics",
                    digest=pending["digest"],
                    minimum_grade="attested",
                    actor="operator.release",
                )
        finally:
            release_mod.current_grade = real_grade
        self.assertEqual(grade.exception.code, RELEASE_GRADE)
        self.assertGreaterEqual(grade_calls["n"], 2)
        self.assertIsNone(pending_world.store.active_release("movement.logistics"))

    def test_seal_attest_activate_supersede_and_recall_roll_back_with_the_journal(self) -> None:
        world, member = self._member()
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
        self.assertEqual(release_mod.current_grade(world.store, sealed["digest"]), "sealed")
        self.assertFalse(any(event["tool"] == "operator.release_attest" for event in world.store.audit_events()))
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                attest(
                    world.store,
                    digest=sealed["digest"],
                    grade="attested",
                    evidence_digest=member,
                    actor="operator.release",
                )
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(release_mod.current_grade(world.store, sealed["digest"]), "sealed")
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

        activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="sealed",
            actor="operator.release",
        )
        successor = self._successor(world, member, sealed)
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertIsNone(world.store.release_closed(sealed["digest"]))
        self.assertFalse(any(event["tool"] == "operator.release_supersede" for event in world.store.audit_events()))
        world.store._db.execute(
            "CREATE TRIGGER deny_close BEFORE INSERT ON release_closed BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        finally:
            world.store._db.execute("DROP TRIGGER deny_close")
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertFalse(any(event["tool"] == "operator.release_supersede" for event in world.store.audit_events()))

        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                recall(world.store, scope="movement.logistics", actor="operator.release")
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertIsNone(world.store.release_closed(sealed["digest"]))
        self.assertFalse(any(event["tool"] == "operator.release_recall" for event in world.store.audit_events()))
        world.store._db.execute(
            "CREATE TRIGGER deny_clear BEFORE DELETE ON release_activation BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                recall(world.store, scope="movement.logistics", actor="operator.release")
        finally:
            world.store._db.execute("DROP TRIGGER deny_clear")
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertFalse(any(event["tool"] == "operator.release_recall" for event in world.store.audit_events()))

    def test_a_read_without_a_session_follows_the_successor(self) -> None:
        world, member, sealed, *_rest = self._activate()
        quiet = self.world("model.quiet", grants=["capabilities.list"], store=world.store, root=world.root)
        first = quiet.facade.call("capabilities_list", {})
        self.assertEqual(first["digest"], sealed["digest"])
        world.facade.call("capabilities_list", {"session": "reader-a"})
        successor = self._successor(world, member, sealed)
        supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        followed = quiet.facade.call("capabilities_list", {})
        self.assertEqual(followed["digest"], successor["digest"])
        with self.assertRaises(Refusal) as pinned:
            world.facade.call("capabilities_list", {})
        self.assertEqual(pinned.exception.code, RELEASE_STALE)

    def test_same_digest_downgrade_is_refused_inside_the_write(self) -> None:
        world, member = self._member()
        sealed = seal(world.store, _body(member), actor="operator.release")
        attest(world.store, digest=sealed["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        first = activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="attested",
            actor="operator.release",
        )
        real_active = world.store.active_release
        calls = {"n": 0}

        def hide_then_show(scope: str):
            calls["n"] += 1
            if calls["n"] == 1:
                return None
            return real_active(scope)

        world.store.active_release = hide_then_show  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as lowered:
                activate(
                    world.store,
                    scope="movement.logistics",
                    digest=sealed["digest"],
                    minimum_grade="sealed",
                    actor="operator.release",
                )
        finally:
            world.store.active_release = real_active  # type: ignore[method-assign]
        self.assertEqual(lowered.exception.code, RELEASE_GRADE)
        self.assertEqual(lowered.exception.message, "Activation cannot lower the minimum grade.")
        self.assertGreaterEqual(calls["n"], 2)
        self.assertEqual(real_active("movement.logistics")["minimum_grade"], "attested")
        self.assertEqual(real_active("movement.logistics")["activated_at"], first["activated_at"])

    def test_session_clear_leaves_other_sessions_in_place(self) -> None:
        world, _member, sealed, *_rest = self._activate()
        successor = self._successor(world, _member, sealed)

        def pin(session_id: str, principal_id: str, digest: str) -> None:
            world.store.pin_release_session(
                session_id=session_id,
                principal_id=principal_id,
                digest=digest,
                release_id=session_id,
                grade="sealed",
                activated_at="2026-11-04T00:00:00Z",
            )

        pin("a-stale", "holder.a", sealed["digest"])
        pin("a-live", "holder.a", successor["digest"])
        pin("b-stale", "holder.b", sealed["digest"])
        world.store._db.execute(
            "UPDATE release_sessions SET status = 'stale' WHERE session_id IN ('a-stale', 'b-stale')"
        )
        cleared = clear_stale_principal(world.store, "holder.a", actor="operator.release")
        self.assertEqual(cleared["cleared"], 1)
        self.assertIsNone(world.store.release_session("a-stale"))
        self.assertEqual(world.store.release_session("a-live")["status"], "active")
        self.assertEqual(world.store.release_session("b-stale")["status"], "stale")
        self.assertEqual(world.store.release_session("b-stale")["principal_id"], "holder.b")
        before = [event for event in world.store.audit_events() if event["tool"] == "operator.release_session_clear"]
        with self.assertRaises(Refusal) as unknown:
            clear_stale_principal(world.store, "holder.missing", actor="operator.release")
        self.assertEqual(unknown.exception.code, RELEASE_STALE)
        self.assertEqual(unknown.exception.message, "That principal has no stale release session.")
        self.assertEqual(
            [event for event in world.store.audit_events() if event["tool"] == "operator.release_session_clear"],
            before,
        )

    def test_seal_attest_activate_and_session_clear_fail_in_both_commit_orders(self) -> None:
        world, member = self._member()
        body = _body(member)

        def fail(_event: dict) -> int:
            raise OSError("disk full")

        original = world.store._append_jsonl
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
        self.assertEqual(release_mod.current_grade(world.store, sealed["digest"]), "sealed")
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

        world.store.pin_release_session(
            session_id="clear-me",
            principal_id="holder.clear",
            digest=sealed["digest"],
            release_id="clear-me",
            grade="sealed",
            activated_at="2026-11-04T00:00:00Z",
        )
        world.store._db.execute("UPDATE release_sessions SET status = 'stale' WHERE session_id = 'clear-me'")
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(Exception):
                clear_stale_principal(world.store, "holder.clear", actor="operator.release")
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(world.store.release_session("clear-me")["status"], "stale")
        self.assertFalse(any(event["tool"] == "operator.release_session_clear" for event in world.store.audit_events()))
        world.store._db.execute(
            "CREATE TRIGGER deny_session BEFORE DELETE ON release_sessions BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                clear_stale_principal(world.store, "holder.clear", actor="operator.release")
        finally:
            world.store._db.execute("DROP TRIGGER deny_session")
        self.assertEqual(world.store.release_session("clear-me")["status"], "stale")
        self.assertFalse(any(event["tool"] == "operator.release_session_clear" for event in world.store.audit_events()))

    def _verify(self, world, digest: str) -> None:
        policy = load_policy(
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
                "release_digest": digest,
            },
            actor=policy.principal_id,
            grants=policy.grants,
        )["identity"]
        attest(
            world.store,
            digest=digest,
            grade="independently_verified",
            evidence_digest=identity,
            actor=policy.principal_id,
        )

    def _arm_other_connection(self, store, action):
        """Run action on the other connection in the gap before this store's write."""
        real = store._commit_with_audit
        state = {"armed": True}

        def wrapped(*args, **kwargs):
            if state["armed"]:
                state["armed"] = False
                action()
            return real(*args, **kwargs)

        store._commit_with_audit = wrapped  # type: ignore[method-assign]
        return real

    def test_supersede_rechecks_the_pointer_on_a_second_connection(self) -> None:
        world, member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        moved = self._successor(world, member, sealed)
        third = _body(member, limits=["third release"])
        third["predecessor"] = sealed["digest"]
        rival = seal(world.store, third, actor="operator.release")
        real = self._arm_other_connection(
            world.store,
            lambda: supersede(
                other, scope="movement.logistics", digest=moved["digest"], actor="operator.release"
            ),
        )
        try:
            with self.assertRaises(Refusal) as raced:
                supersede(world.store, scope="movement.logistics", digest=rival["digest"], actor="operator.release")
        finally:
            world.store._commit_with_audit = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_ACTIVE)
        self.assertEqual(raced.exception.message, "The active release changed before the write.")
        pointer = world.store.active_release("movement.logistics")
        assert pointer is not None
        self.assertEqual(pointer["digest"], moved["digest"])
        self.assertIsNone(world.store.release_closed(moved["digest"]))
        self.assertEqual(world.store.release_closed(sealed["digest"]), "superseded")
        later = _body(member, limits=["after the race"])
        later["predecessor"] = moved["digest"]
        follow = seal(world.store, later, actor="operator.release")
        decoy = "sha256:" + "ab" * 32
        other = Store(world.store.root)

        def move_pointer() -> None:
            other._db.execute(
                "UPDATE release_activation SET digest = ? WHERE scope = ?",
                (decoy, "movement.logistics"),
            )

        real = self._arm_other_connection(world.store, move_pointer)
        try:
            with self.assertRaises(Refusal) as moved_pointer:
                supersede(world.store, scope="movement.logistics", digest=follow["digest"], actor="operator.release")
        finally:
            world.store._commit_with_audit = real  # type: ignore[method-assign]
        self.assertEqual(moved_pointer.exception.message, "The active release changed before the write.")
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], decoy)
        self.assertIsNone(world.store.release_closed(moved["digest"]))
        other._db.execute(
            "UPDATE release_activation SET digest = ? WHERE scope = ?",
            (moved["digest"], "movement.logistics"),
        )
        other.close()
        again = _body(member, limits=["status changed under the same pointer"])
        again["predecessor"] = moved["digest"]
        same_pointer = seal(world.store, again, actor="operator.release")
        real_closed = world.store.release_closed
        world.store.release_closed = lambda _digest: "superseded"  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as closed:
                supersede(
                    world.store,
                    scope="movement.logistics",
                    digest=same_pointer["digest"],
                    actor="operator.release",
                )
        finally:
            world.store.release_closed = real_closed  # type: ignore[method-assign]
        self.assertEqual(closed.exception.message, "The active release changed before the write.")
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], moved["digest"])
        self.assertIsNone(real_closed(moved["digest"]))

    def test_recall_rechecks_the_pointer_on_a_second_connection(self) -> None:
        world, member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        moved = self._successor(world, member, sealed)
        real = self._arm_other_connection(
            world.store,
            lambda: supersede(
                other, scope="movement.logistics", digest=moved["digest"], actor="operator.release"
            ),
        )
        try:
            with self.assertRaises(Refusal) as raced:
                recall(world.store, scope="movement.logistics", actor="operator.release")
        finally:
            world.store._commit_with_audit = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_ACTIVE)
        self.assertEqual(raced.exception.message, "The active release changed before the write.")
        pointer = world.store.active_release("movement.logistics")
        assert pointer is not None
        self.assertEqual(pointer["digest"], moved["digest"])
        self.assertIsNone(world.store.release_closed(moved["digest"]))
        self.assertEqual(world.store.release_closed(sealed["digest"]), "superseded")
        decoy = "sha256:" + "cd" * 32
        other = Store(world.store.root)

        def move_pointer() -> None:
            other._db.execute(
                "UPDATE release_activation SET digest = ? WHERE scope = ?",
                (decoy, "movement.logistics"),
            )

        real = self._arm_other_connection(world.store, move_pointer)
        try:
            with self.assertRaises(Refusal) as moved_pointer:
                recall(world.store, scope="movement.logistics", actor="operator.release")
        finally:
            world.store._commit_with_audit = real  # type: ignore[method-assign]
        self.assertEqual(moved_pointer.exception.message, "The active release changed before the write.")
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], decoy)
        self.assertIsNone(world.store.release_closed(moved["digest"]))
        other._db.execute(
            "UPDATE release_activation SET digest = ? WHERE scope = ?",
            (moved["digest"], "movement.logistics"),
        )
        other.close()
        real_closed = world.store.release_closed
        world.store.release_closed = lambda _digest: "superseded"  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as closed:
                recall(world.store, scope="movement.logistics", actor="operator.release")
        finally:
            world.store.release_closed = real_closed  # type: ignore[method-assign]
        self.assertEqual(closed.exception.message, "The active release changed before the write.")
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], moved["digest"])
        self.assertIsNone(real_closed(moved["digest"]))

    def test_supersede_carries_the_predecessors_minimum_grade(self) -> None:
        world, member = self._member()
        high_body = _body(member, limits=["verified floor"])
        high_body["scope"] = "market.risk"
        high_body["release_id"] = "trade.fixture"
        high = seal(world.store, high_body, actor="operator.release")
        attest(world.store, digest=high["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        self._verify(world, high["digest"])
        activate(
            world.store,
            scope="market.risk",
            digest=high["digest"],
            minimum_grade="independently_verified",
            actor="operator.release",
        )
        nxt = _body(member, limits=["verified successor"])
        nxt["scope"] = "market.risk"
        nxt["release_id"] = "trade.successor"
        nxt["predecessor"] = high["digest"]
        successor = seal(world.store, nxt, actor="operator.release")
        attest(
            world.store,
            digest=successor["digest"],
            grade="attested",
            evidence_digest=member,
            actor="operator.release",
        )
        self._verify(world, successor["digest"])
        supersede(world.store, scope="market.risk", digest=successor["digest"], actor="operator.release")
        self.assertEqual(
            world.store.active_release("market.risk")["minimum_grade"],
            "independently_verified",
        )

        low = seal(world.store, _body(member, limits=["attested floor"]), actor="operator.release")
        attest(world.store, digest=low["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        activate(
            world.store,
            scope="movement.logistics",
            digest=low["digest"],
            minimum_grade="attested",
            actor="operator.release",
        )
        raised = _body(member, limits=["higher successor grade"])
        raised["predecessor"] = low["digest"]
        raised_sealed = seal(world.store, raised, actor="operator.release")
        attest(
            world.store,
            digest=raised_sealed["digest"],
            grade="attested",
            evidence_digest=member,
            actor="operator.release",
        )
        self._verify(world, raised_sealed["digest"])
        self.assertEqual(release_mod.current_grade(world.store, raised_sealed["digest"]), "independently_verified")
        supersede(world.store, scope="movement.logistics", digest=raised_sealed["digest"], actor="operator.release")
        self.assertEqual(world.store.active_release("movement.logistics")["minimum_grade"], "attested")

    def test_a_supersede_during_the_stamp_pins_the_session_stale(self) -> None:
        world, member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        moved = self._successor(world, member, sealed)
        real = world.store.run_immediate

        def wrapped(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=moved["digest"], actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = wrapped  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                world.facade.call(
                    "capabilities_list",
                    {"session": "reader-race", "release_scope": "movement.logistics"},
                )
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_STALE)
        self.assertEqual(raced.exception.envelope["digest"], sealed["digest"])
        self.assertEqual(raced.exception.envelope["successor"], moved["digest"])
        pinned = world.store.release_session("reader-race")
        assert pinned is not None
        self.assertEqual(pinned["status"], "stale")
        self.assertEqual(pinned["digest"], sealed["digest"])
        self.assertEqual(pinned["successor"], moved["digest"])
        notices = [row for row in world.store.release_notices() if row["session_id"] == "reader-race"]
        self.assertTrue(notices)
        self.assertEqual(notices[-1]["kind"], "supersede")
        self.assertTrue(
            any(
                event["tool"] == "operator.release_notify"
                and event["detail"].get("session") == "reader-race"
                and event["detail"].get("phase") == "supersede"
                for event in world.store.audit_events()
            )
        )
        self.assertTrue(
            any(
                event["tool"] == "operator.release_notify" and event["detail"].get("session") == "reader-race"
                for event in world.store.audit_events()
            )
        )
        with self.assertRaises(Refusal) as again:
            world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        self.assertEqual(again.exception.code, RELEASE_STALE)
        self.assertEqual(again.exception.envelope["successor"], moved["digest"])
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], moved["digest"])

    def test_a_duplicate_seal_or_attest_is_a_refusal(self) -> None:
        release_mod_current = release_mod.current_grade
        world, member = self._member()
        body = _body(member)
        other = Store(world.store.root)
        real = world.store._commit_with_audit

        def seal_first(*args, **kwargs):
            seal(other, body, actor="operator.release")
            return real(*args, **kwargs)

        world.store._commit_with_audit = seal_first  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                seal(world.store, body, actor="operator.release")
        finally:
            world.store._commit_with_audit = real  # type: ignore[method-assign]
        self.assertEqual(raced.exception.code, "release_already_sealed")
        self.assertEqual(raced.exception.message, "That release is already sealed.")
        self.assertEqual(
            len([event for event in world.store.audit_events() if event["tool"] == "operator.release_seal"]),
            1,
        )
        sealed = world.store.get_release(
            [event["subject_digest"] for event in world.store.audit_events() if event["tool"] == "operator.release_seal"][0]
        )
        assert sealed is not None
        path = world.root / "body.json"
        path.write_text(json.dumps(body), encoding="utf-8")
        policy = write_policy(
            world.root,
            "operator.release",
            ["operator.release_seal", "operator.release_attest"],
            instruments=["logistics.operational_records@1.0.0"],
        )
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(
                [
                    "release-seal",
                    "--policy",
                    str(policy),
                    "--evidence-root",
                    str(world.store.root),
                    "--body",
                    str(path),
                ]
            )
        self.assertEqual(code, 2)
        self.assertIn("release_already_sealed", err.getvalue())
        self.assertIn("already sealed", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        real_get = Store.get_release

        def hide_first(self, digest: str):
            if not hasattr(hide_first, "seen"):
                hide_first.seen = True  # type: ignore[attr-defined]
                return None
            return real_get(self, digest)

        Store.get_release = hide_first  # type: ignore[method-assign]
        err = io.StringIO()
        try:
            with redirect_stderr(err):
                code = main(
                    [
                        "release-seal",
                        "--policy",
                        str(policy),
                        "--evidence-root",
                        str(world.store.root),
                        "--body",
                        str(path),
                    ]
                )
        finally:
            Store.get_release = real_get  # type: ignore[method-assign]
        self.assertEqual(code, 2)
        self.assertIn("already sealed", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual(
            len([event for event in world.store.audit_events() if event["tool"] == "operator.release_seal"]),
            1,
        )
        attest(world.store, digest=sealed["digest"], grade="attested", evidence_digest=member, actor="operator.release")
        before = len([event for event in world.store.audit_events() if event["tool"] == "operator.release_attest"])
        other_attest = Store(world.store.root)

        def attest_first(*args, **kwargs):
            attest(
                other_attest,
                digest=sealed["digest"],
                grade="attested",
                evidence_digest=member,
                actor="operator.release",
            )
            return real(*args, **kwargs)

        # The first attest already recorded the grade. A second connection racing the same grade
        # is the loser when its insert starts after that commit.
        world.store._commit_with_audit = attest_first  # type: ignore[method-assign]
        release_mod.current_grade = lambda _store, _digest: "sealed"  # type: ignore[assignment]
        try:
            with self.assertRaises(Refusal) as duplicate:
                attest(
                    world.store,
                    digest=sealed["digest"],
                    grade="attested",
                    evidence_digest=member,
                    actor="operator.release",
                )
        finally:
            world.store._commit_with_audit = real  # type: ignore[method-assign]
            release_mod.current_grade = release_mod_current
            other_attest.close()
            other.close()
        self.assertEqual(duplicate.exception.code, RELEASE_GRADE)
        self.assertEqual(duplicate.exception.message, "That grade is already recorded.")
        self.assertEqual(
            len([event for event in world.store.audit_events() if event["tool"] == "operator.release_attest"]),
            before,
        )
        err = io.StringIO()
        release_mod.current_grade = lambda _store, _digest: "sealed"  # type: ignore[assignment]
        try:
            with redirect_stderr(err):
                code = main(
                    [
                        "release-attest",
                        "--policy",
                        str(policy),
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
        finally:
            release_mod.current_grade = release_mod_current
        self.assertEqual(code, 2)
        self.assertIn("already recorded", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_a_closed_release_cannot_be_attested(self) -> None:
        world, member, sealed, *_rest = self._activate()
        successor = self._successor(world, member, sealed)
        supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        before = len([event for event in world.store.audit_events() if event["tool"] == "operator.release_attest"])
        with self.assertRaises(Refusal) as closed:
            attest(
                world.store,
                digest=sealed["digest"],
                grade="attested",
                evidence_digest=member,
                actor="operator.release",
            )
        self.assertEqual(closed.exception.code, RELEASE_ACTIVE)
        self.assertEqual(closed.exception.message, "A recalled or superseded release cannot be attested.")
        self.assertEqual(release_mod.current_grade(world.store, sealed["digest"]), "sealed")
        recall(world.store, scope="movement.logistics", actor="operator.release")
        with self.assertRaises(Refusal) as recalled:
            attest(
                world.store,
                digest=successor["digest"],
                grade="attested",
                evidence_digest=member,
                actor="operator.release",
            )
        self.assertEqual(recalled.exception.message, "A recalled or superseded release cannot be attested.")
        self.assertEqual(
            len([event for event in world.store.audit_events() if event["tool"] == "operator.release_attest"]),
            before,
        )

    def test_a_read_with_no_session_is_served_from_the_release_that_wins_the_race(self) -> None:
        world, member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        moved = self._successor(world, member, sealed)
        real = world.store.run_immediate

        def supersede_first(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=moved["digest"], actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = supersede_first  # type: ignore[method-assign]
        try:
            served = world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
        self.assertEqual(served["digest"], moved["digest"])
        self.assertIsNone(world.store.stale_session_for_principal(world.facade.policy.principal_id))

        def recall_first(change, audit_of=None):
            recall(other, scope="movement.logistics", actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = recall_first  # type: ignore[method-assign]
        try:
            quiet = world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        self.assertNotIn("digest", quiet)

    def test_a_recall_during_the_stamp_is_labeled_recall(self) -> None:
        world, member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        real = world.store.run_immediate

        def recall_first(change, audit_of=None):
            recall(other, scope="movement.logistics", actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = recall_first  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                world.facade.call(
                    "capabilities_list",
                    {"session": "reader-recall", "release_scope": "movement.logistics"},
                )
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_STALE)
        self.assertEqual(raced.exception.message, "This session is pinned to a recalled release.")
        self.assertIsNone(raced.exception.envelope["successor"])
        pinned = world.store.release_session("reader-recall")
        assert pinned is not None
        self.assertEqual(pinned["status"], "stale")
        notices = [row for row in world.store.release_notices() if row["session_id"] == "reader-recall"]
        self.assertTrue(notices)
        self.assertEqual(notices[-1]["kind"], "recall")
        self.assertTrue(
            any(
                event["tool"] == "operator.release_notify" and event["detail"].get("phase") == "recall"
                for event in world.store.audit_events()
            )
        )

    def test_attest_rechecks_a_release_closed_by_another_connection(self) -> None:
        world, member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        moved = self._successor(world, member, sealed)
        real = world.store._commit_with_audit

        def close_first(*args, **kwargs):
            supersede(other, scope="movement.logistics", digest=moved["digest"], actor="operator.release")
            return real(*args, **kwargs)

        world.store._commit_with_audit = close_first  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                attest(
                    world.store,
                    digest=sealed["digest"],
                    grade="attested",
                    evidence_digest=member,
                    actor="operator.release",
                )
        finally:
            world.store._commit_with_audit = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_ACTIVE)
        self.assertEqual(raced.exception.message, "A recalled or superseded release cannot be attested.")
        self.assertEqual(release_mod.current_grade(world.store, sealed["digest"]), "sealed")
        self.assertFalse(any(event["tool"] == "operator.release_attest" for event in world.store.audit_events()))

    def test_a_locked_store_is_a_retryable_refusal(self) -> None:
        world = self.world(grants=["capabilities.list"])

        def locked(*_args, **_kwargs):
            err = sqlite3.OperationalError("interrupted")
            err.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise err

        world.store.active_releases = locked  # type: ignore[method-assign]
        with self.assertRaises(Refusal) as busy:
            world.facade.call("capabilities_list", {})
        self.assertEqual(busy.exception.code, "store_busy")
        self.assertFalse(busy.exception.final)
        self.assertFalse(busy.exception.as_dict()["final"])

        def misnamed(*_args, **_kwargs):
            raise sqlite3.OperationalError("no such table: busy_jobs")

        world.store.active_releases = misnamed  # type: ignore[method-assign]
        with self.assertRaises(Refusal) as other:
            world.facade.call("capabilities_list", {})
        self.assertEqual(other.exception.code, "internal_error")

    def _busy(self) -> sqlite3.OperationalError:
        err = sqlite3.OperationalError("interrupted")
        err.sqlite_errorcode = sqlite3.SQLITE_BUSY
        return err

    def test_release_recall_under_a_lock_exits_2_without_a_partial_write(self) -> None:
        world, _member, sealed, *_rest = self._activate()
        policy = write_policy(world.root, "operator.release", ["operator.release_recall"])
        original = Store._append_jsonl

        def _busy_error() -> sqlite3.OperationalError:
            err = sqlite3.OperationalError("interrupted")
            err.sqlite_errorcode = sqlite3.SQLITE_BUSY
            return err

        def fail_append(self, _event: dict) -> int:
            raise _busy_error()

        Store._append_jsonl = fail_append  # type: ignore[method-assign]
        err = io.StringIO()
        code = None
        try:
            with redirect_stderr(err):
                code = main(
                    [
                        "release-recall",
                        "--policy",
                        str(policy),
                        "--evidence-root",
                        str(world.store.root),
                        "--scope",
                        "movement.logistics",
                    ]
                )
        except sqlite3.OperationalError:
            code = 1
        finally:
            Store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(code, 2)
        self.assertIn("store_busy", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertIsNone(world.store.release_closed(sealed["digest"]))
        self.assertFalse(any(event["tool"] == "operator.release_recall" for event in world.store.audit_events()))

    def test_a_lock_during_the_notify_audit_is_store_busy_and_leaves_no_orphan(self) -> None:
        world, member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        moved = self._successor(world, member, sealed)
        real = world.store.run_immediate
        original = Store._append_jsonl

        def wrapped(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=moved["digest"], actor="operator.release")

            def fail_append(self, _event: dict) -> int:
                err = sqlite3.OperationalError("interrupted")
                err.sqlite_errorcode = sqlite3.SQLITE_LOCKED
                raise err

            Store._append_jsonl = fail_append  # type: ignore[method-assign]
            try:
                return real(change, audit_of)
            finally:
                Store._append_jsonl = original  # type: ignore[method-assign]

        world.store.run_immediate = wrapped  # type: ignore[method-assign]
        before = len(world.store.release_notices())
        try:
            with self.assertRaises(Refusal) as busy:
                world.facade.call(
                    "capabilities_list",
                    {"session": "reader-lock", "release_scope": "movement.logistics"},
                )
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            Store._append_jsonl = original  # type: ignore[method-assign]
            other.close()
        self.assertEqual(busy.exception.code, "store_busy")
        self.assertFalse(busy.exception.final)
        self.assertIsNone(world.store.release_session("reader-lock"))
        self.assertEqual(len(world.store.release_notices()), before)
        self.assertFalse(
            any(event["detail"].get("session") == "reader-lock" for event in world.store.audit_events())
        )

    def test_a_holder_of_a_stale_session_is_refused_without_presenting_it(self) -> None:
        world, member, sealed, *_rest = self._activate()
        world.facade.call("capabilities_list", {"session": "reader-hold", "release_scope": "movement.logistics"})
        other = Store(world.store.root)
        moved = self._successor(world, member, sealed)
        real = world.store.run_immediate

        def supersede_first(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=moved["digest"], actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = supersede_first  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_STALE)
        self.assertEqual(raced.exception.message, "This session is pinned to a superseded release.")
        self.assertEqual(raced.exception.envelope["successor"], moved["digest"])
        self.assertEqual(world.store.release_session("reader-hold")["status"], "stale")

    def _read_calls(self, evidence: str, left: str, right: str, review: dict) -> dict:
        return {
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

    def test_a_sessionless_supersede_stamps_the_winning_release(self) -> None:
        world, member, sealed, evidence, left, right, review = self._activate()
        calls = self._read_calls(evidence, left, right, review)
        self.assertEqual(set(calls), set(READ_TOOLS))
        current = sealed
        other = Store(world.store.root)
        try:
            for name, arguments in calls.items():
                nxt = _body(member, limits=[f"stamp-{name}"])
                nxt["release_id"] = f"win.{name}"
                nxt["predecessor"] = current["digest"]
                successor = seal(world.store, nxt, actor="operator.release")
                attest(
                    world.store,
                    digest=successor["digest"],
                    grade="attested",
                    evidence_digest=member,
                    actor="operator.release",
                )
                real = world.store.run_immediate

                def supersede_first(change, audit_of=None, _successor=successor):
                    supersede(
                        other,
                        scope="movement.logistics",
                        digest=_successor["digest"],
                        actor="operator.release",
                    )
                    return real(change, audit_of)

                world.store.run_immediate = supersede_first  # type: ignore[method-assign]
                try:
                    body = world.facade.call(name, {**arguments, "release_scope": "movement.logistics"})
                finally:
                    world.store.run_immediate = real  # type: ignore[method-assign]
                pointer = world.store.active_release("movement.logistics")
                stored = world.store.get_release(successor["digest"])
                assert pointer is not None and stored is not None
                self.assertEqual(body["digest"], successor["digest"], name)
                self.assertEqual(body["release_id"], stored["manifest"]["release_id"], name)
                self.assertEqual(body["grade"], "attested", name)
                self.assertEqual(body["activated_at"], pointer["activated_at"], name)
                self.assertNotEqual(body["release_id"], "caravan.fixture", name)
                current = successor
        finally:
            other.close()

    def test_a_sessionless_recall_matches_a_read_with_no_active_release(self) -> None:
        world, member, sealed, evidence, left, right, review = self._activate()
        recall(world.store, scope="movement.logistics", actor="operator.release")
        calls = self._read_calls(evidence, left, right, review)
        self.assertEqual(set(calls), set(READ_TOOLS))
        quiet = {
            name: world.facade.call(name, {**arguments, "release_scope": "movement.logistics"})
            for name, arguments in calls.items()
        }
        for name, body in quiet.items():
            self.assertNotIn("release_id", body, name)
            self.assertNotIn("activated_at", body, name)
        other = Store(world.store.root)
        try:
            for name, arguments in calls.items():
                nxt = _body(member, limits=[f"recall-{name}"])
                nxt["release_id"] = f"gone.{name}"
                live = seal(world.store, nxt, actor="operator.release")
                activate(
                    world.store,
                    scope="movement.logistics",
                    digest=live["digest"],
                    minimum_grade="sealed",
                    actor="operator.release",
                )
                retrievals = int(
                    world.store._db.execute("SELECT COUNT(*) FROM release_retrievals").fetchone()[0]
                )
                notices = len(world.store.release_notices())
                sessions = int(world.store._db.execute("SELECT COUNT(*) FROM release_sessions").fetchone()[0])
                audits = len(world.store.audit_events())
                real = world.store.run_immediate

                def recall_first(change, audit_of=None):
                    recall(other, scope="movement.logistics", actor="operator.release")
                    return real(change, audit_of)

                world.store.run_immediate = recall_first  # type: ignore[method-assign]
                try:
                    body = world.facade.call(name, {**arguments, "release_scope": "movement.logistics"})
                finally:
                    world.store.run_immediate = real  # type: ignore[method-assign]
                self.assertEqual(body, quiet[name], name)
                self.assertEqual(
                    int(world.store._db.execute("SELECT COUNT(*) FROM release_retrievals").fetchone()[0]),
                    retrievals,
                    name,
                )
                self.assertEqual(len(world.store.release_notices()), notices, name)
                self.assertEqual(
                    int(world.store._db.execute("SELECT COUNT(*) FROM release_sessions").fetchone()[0]),
                    sessions,
                    name,
                )
                new_audits = world.store.audit_events()[audits:]
                self.assertTrue(new_audits, name)
                self.assertTrue(all(event["tool"] == "operator.release_recall" for event in new_audits), name)
        finally:
            other.close()

    def test_a_standalone_audit_lock_is_store_busy(self) -> None:
        world = self.world(grants=["capabilities.list"])
        before = len(world.store.audit_events())
        original = world.store._append_jsonl

        def fail(_event: dict) -> int:
            err = sqlite3.OperationalError("interrupted")
            err.sqlite_errorcode = 773
            raise err

        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as busy:
                world.store.audit(
                    principal_id="operator.release",
                    kind="release",
                    tool="operator.checkpoint",
                    code=None,
                    subject_digest=None,
                    detail={"phase": "probe"},
                )
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(busy.exception.code, "store_busy")
        self.assertFalse(busy.exception.final)
        self.assertEqual(len(world.store.audit_events()), before)

    def test_extended_sqlite_busy_codes_are_store_busy(self) -> None:
        world = self.world(grants=["capabilities.list"])
        for code in (5, 6, 261, 262, 517, 518, 773):

            def locked(*_args, _code=code, **_kwargs):
                err = sqlite3.OperationalError("extended")
                err.sqlite_errorcode = _code
                raise err

            world.store.active_releases = locked  # type: ignore[method-assign]
            with self.assertRaises(Refusal) as busy:
                world.facade.call("capabilities_list", {})
            self.assertEqual(busy.exception.code, "store_busy", code)
            self.assertFalse(busy.exception.final, code)

        def ioerr(*_args, **_kwargs):
            err = sqlite3.OperationalError("disk I/O error")
            err.sqlite_errorcode = 10
            raise err

        world.store.active_releases = ioerr  # type: ignore[method-assign]
        with self.assertRaises(Refusal) as other:
            world.facade.call("capabilities_list", {})
        self.assertEqual(other.exception.code, "internal_error")

    def test_a_cleared_pointer_without_a_closed_row_is_labeled_recall(self) -> None:
        world, _member, _sealed, *_rest = self._activate()
        other = Store(world.store.root)
        real = world.store.run_immediate

        def clear_first(change, audit_of=None):
            other._db.execute("DELETE FROM release_activation WHERE scope = ?", ("movement.logistics",))
            return real(change, audit_of)

        world.store.run_immediate = clear_first  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                world.facade.call(
                    "capabilities_list",
                    {"session": "reader-open", "release_scope": "movement.logistics"},
                )
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_STALE)
        notices = [row for row in world.store.release_notices() if row["session_id"] == "reader-open"]
        self.assertEqual(notices[-1]["kind"], "recall")
        self.assertTrue(
            any(
                event["tool"] == "operator.release_notify"
                and event["detail"].get("session") == "reader-open"
                and event["detail"].get("phase") == "recall"
                for event in world.store.audit_events()
            )
        )

    def test_a_recalled_digest_still_on_the_pointer_is_labeled_recall(self) -> None:
        world, _member, sealed, *_rest = self._activate()
        other = Store(world.store.root)
        real = world.store.run_immediate

        def mark_first(change, audit_of=None):
            other.mark_release_closed(sealed["digest"], "recalled")
            return real(change, audit_of)

        world.store.run_immediate = mark_first  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                world.facade.call(
                    "capabilities_list",
                    {"session": "reader-marked", "release_scope": "movement.logistics"},
                )
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(raced.exception.code, RELEASE_STALE)
        notices = [row for row in world.store.release_notices() if row["session_id"] == "reader-marked"]
        self.assertEqual(notices[-1]["kind"], "recall")
        self.assertTrue(
            any(
                event["tool"] == "operator.release_notify"
                and event["detail"].get("session") == "reader-marked"
                and event["detail"].get("phase") == "recall"
                for event in world.store.audit_events()
            )
        )

    def _raced_successor(self, world, member: str, sealed: dict, *, release_id: str, limits: list[str]):
        other_member = world.store.retain_result(
            {"schema": "odsp.result.v1", "marker": release_id},
            principal_id="operator.release",
        )["digest"]
        nxt = _body(other_member, limits=limits)
        nxt["release_id"] = release_id
        nxt["predecessor"] = sealed["digest"]
        successor = seal(world.store, nxt, actor="operator.release")
        attest(
            world.store,
            digest=successor["digest"],
            grade="attested",
            evidence_digest=member,
            actor="operator.release",
        )
        return successor, other_member

    def test_a_sessionless_supersede_records_the_winners_release(self) -> None:
        world, member, sealed, *_rest = self._activate()
        successor, _other_member = self._raced_successor(
            world, member, sealed, release_id="win.retrieval", limits=["winner retrieval"]
        )
        other = Store(world.store.root)
        real = world.store.run_immediate

        def supersede_first(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = supersede_first  # type: ignore[method-assign]
        try:
            body = world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        rows = [
            row[0]
            for row in world.store._db.execute("SELECT digest FROM release_retrievals").fetchall()
        ]
        self.assertEqual(body["digest"], successor["digest"])
        self.assertIn(successor["digest"], rows, "winner release was not retrieved")
        self.assertNotIn(sealed["digest"], rows, "predecessor release was retrieved")

    def test_a_sessionless_supersede_records_the_winners_members(self) -> None:
        world, member, sealed, *_rest = self._activate()
        successor, other_member = self._raced_successor(
            world, member, sealed, release_id="win.members", limits=["winner members"]
        )
        other = Store(world.store.root)
        real = world.store.run_immediate

        def supersede_first(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = supersede_first  # type: ignore[method-assign]
        try:
            world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        rows = [
            row[0]
            for row in world.store._db.execute("SELECT digest FROM release_retrievals").fetchall()
        ]
        self.assertIn(other_member, rows, "winner member was not retrieved")
        self.assertNotIn(member, rows, "predecessor member was retrieved")

    def test_a_sessionless_supersede_stamps_the_winners_grade(self) -> None:
        world, member, sealed, *_rest = self._activate()
        successor, _other_member = self._raced_successor(
            world, member, sealed, release_id="win.grade", limits=["winner grade"]
        )
        self._verify(world, successor["digest"])
        self.assertEqual(release_mod.current_grade(world.store, successor["digest"]), "independently_verified")
        other = Store(world.store.root)
        real = world.store.run_immediate

        def supersede_first(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = supersede_first  # type: ignore[method-assign]
        try:
            body = world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        self.assertEqual(body["grade"], "independently_verified")
        self.assertEqual(body["release_id"], "win.grade")

    def test_a_sessionless_supersede_stamps_the_winners_activation_time(self) -> None:
        world, member, sealed, *_rest = self._activate()
        successor, _other_member = self._raced_successor(
            world, member, sealed, release_id="win.when", limits=["winner time"]
        )
        world.store._db.execute(
            "UPDATE release_activation SET activated_at = ? WHERE scope = ?",
            ("2020-01-01T00:00:00Z", "movement.logistics"),
        )
        other = Store(world.store.root)
        real = world.store.run_immediate

        def supersede_first(change, audit_of=None):
            supersede(other, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
            return real(change, audit_of)

        world.store.run_immediate = supersede_first  # type: ignore[method-assign]
        try:
            body = world.facade.call("capabilities_list", {"release_scope": "movement.logistics"})
        finally:
            world.store.run_immediate = real  # type: ignore[method-assign]
            other.close()
        pointer = world.store.active_release("movement.logistics")
        assert pointer is not None
        self.assertEqual(body["activated_at"], pointer["activated_at"])
        self.assertNotEqual(body["activated_at"], "2020-01-01T00:00:00Z")

    def test_a_busy_commit_after_the_audit_line_leaves_no_partial_write(self) -> None:
        world, _member, sealed, *_rest = self._activate()
        real_commit = world.store._commit_audit

        def fail_commit() -> None:
            err = sqlite3.OperationalError("interrupted")
            err.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise err

        world.store._commit_audit = fail_commit  # type: ignore[method-assign]
        try:
            with self.assertRaises(sqlite3.OperationalError):
                recall(world.store, scope="movement.logistics", actor="operator.release")
        finally:
            world.store._commit_audit = real_commit  # type: ignore[method-assign]
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertIsNone(world.store.release_closed(sealed["digest"]))
        self.assertFalse(any(event["tool"] == "operator.release_recall" for event in world.store.audit_events()))
        self.assertTrue(world.store.journal_consistent(), "a busy commit left an orphan audit line")

    def test_a_locked_message_without_a_busy_code_is_internal_error(self) -> None:
        world = self.world(grants=["capabilities.list"])

        def locked_words(*_args, **_kwargs):
            err = sqlite3.OperationalError("database is locked")
            err.sqlite_errorcode = 10
            raise err

        world.store.active_releases = locked_words  # type: ignore[method-assign]
        with self.assertRaises(Refusal) as refused:
            world.facade.call("capabilities_list", {})
        self.assertEqual(refused.exception.code, "internal_error")
        self.assertTrue(refused.exception.final)
        bare = sqlite3.OperationalError("database is locked")
        bare.sqlite_errorcode = 10
        self.assertFalse(is_sqlite_busy(bare))

    def test_a_journal_error_with_a_busy_cause_is_internal_error(self) -> None:
        world = self.world(grants=["capabilities.list"])

        def caused(*_args, **_kwargs):
            err = sqlite3.OperationalError("interrupted")
            err.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise JournalError("audit journal write failed") from err

        world.store.active_releases = caused  # type: ignore[method-assign]
        with self.assertRaises(Refusal) as wrapped:
            world.facade.call("capabilities_list", {})
        self.assertEqual(wrapped.exception.code, "internal_error")
        self.assertFalse(is_sqlite_busy(wrapped.exception))

    def test_a_recall_under_an_extended_busy_code_is_store_busy(self) -> None:
        world, _member, sealed, *_rest = self._activate()
        policy = write_policy(world.root, "operator.release", ["operator.release_recall"])
        original = Store._append_jsonl

        def fail_append(self, _event: dict) -> int:
            err = sqlite3.OperationalError("interrupted")
            err.sqlite_errorcode = 773
            raise err

        Store._append_jsonl = fail_append  # type: ignore[method-assign]
        err = io.StringIO()
        try:
            with redirect_stderr(err):
                code = main(
                    [
                        "release-recall",
                        "--policy",
                        str(policy),
                        "--evidence-root",
                        str(world.store.root),
                        "--scope",
                        "movement.logistics",
                    ]
                )
        finally:
            Store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(code, 2)
        self.assertIn("store_busy", err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertTrue(world.store.journal_consistent())

    def test_a_simulated_store_busy_is_audited_when_the_lock_is_not_held(self) -> None:
        world = self.world(grants=["capabilities.list"])
        before = len(world.store.audit_events())

        def locked(*_args, **_kwargs):
            err = sqlite3.OperationalError("interrupted")
            err.sqlite_errorcode = sqlite3.SQLITE_BUSY
            raise err

        world.store.active_releases = locked  # type: ignore[method-assign]
        with self.assertRaises(Refusal) as busy:
            world.facade.call("capabilities_list", {})
        self.assertEqual(busy.exception.code, "store_busy")
        self.assertFalse(busy.exception.final)
        codes = [event["code"] for event in world.store.audit_events()[before:]]
        self.assertIn("store_busy", codes)
