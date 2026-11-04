# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
from contextlib import redirect_stderr

import odsp.release as release_mod
from odsp.canonical import digest_of
from odsp.instruments.logistics_records import read_records
from odsp.operator import main
from odsp.refusals import RELEASE_ACTIVE, RELEASE_EVIDENCE, Refusal
from odsp.release import activate, attest, authorize_join, join_releases, recall, seal, supersede
from odsp.store import JournalError
from odsp.surface import TOOLS
from tests.support import CAPTURE, OdspTest, write_policy
from tests.test_release import _body, _catalog


class ReleaseJoinTest(OdspTest):
    def _sealed(self, world, member: str, scope: str, release_id: str) -> str:
        body = _body(member)
        body["scope"] = scope
        body["release_id"] = release_id
        return seal(world.store, body, actor="operator.release")["digest"]

    def test_a_join_is_unresolved_until_an_operator_authorizes_the_mapping(self) -> None:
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
        member = world.store.retain_result(result, principal_id="operator.release")["digest"]
        movement = self._sealed(world, member, "movement.logistics", "caravan.fixture")
        market = self._sealed(world, member, "market.risk", "tradewind.fixture")
        land = self._sealed(world, member, "land.legal", "landshark.fixture")
        self.assertNotEqual(movement, market)
        unresolved = join_releases(world.store, left_digest=movement, right_digest=market)
        self.assertEqual(unresolved["status"], "UNRESOLVED")
        self.assertFalse(unresolved["identities_collapsed"])
        self.assertFalse(unresolved["authorizes_equipment"])
        self.assertNotEqual(unresolved["left"], unresolved["right"])
        authorized = authorize_join(
            world.store,
            left_digest=movement,
            right_digest=market,
            evidence=[member],
            actor="operator.release",
        )
        self.assertEqual(authorized["status"], "authorized")
        self.assertFalse(authorized["identities_collapsed"])
        joined = join_releases(world.store, left_digest=market, right_digest=movement)
        self.assertEqual(joined["status"], "joined")
        self.assertEqual(set(joined["evidence"]), {member})
        self.assertNotEqual(joined["left"], joined["right"])
        self.assertEqual(join_releases(world.store, left_digest=market, right_digest=land)["status"], "UNRESOLVED")
        before = len(world.store.audit_events())
        with self.assertRaises(Refusal) as repeated:
            authorize_join(
                world.store,
                left_digest=market,
                right_digest=movement,
                evidence=[member],
                actor="operator.release",
            )
        self.assertEqual(str(repeated.exception), "That join is already authorized.")
        self.assertEqual(len(world.store.audit_events()), before)
        denied = write_policy(world.root, "operator.other", ["plan.admit"])
        err = io.StringIO()
        with redirect_stderr(err):
            code = main(
            [
                "release-join",
                "--policy",
                str(denied),
                "--evidence-root",
                str(world.store.root),
                "--left",
                movement,
                "--right",
                land,
                "--evidence",
                member,
            ]
        )
        self.assertEqual(code, 2)
        self.assertIn("cannot authorize a join", err.getvalue())
        self.assertNotIn("release_join", TOOLS)

    def test_join_guards_refuse_before_an_audit_row(self) -> None:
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
        member = world.store.retain_result(result, principal_id="operator.release")["digest"]
        other = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        movement = self._sealed(world, member, "movement.logistics", "caravan.fixture")
        market = self._sealed(world, member, "market.risk", "tradewind.fixture")
        same_scope = self._sealed(world, member, "movement.logistics", "second.fixture")
        missing = "sha256:" + "ab" * 32

        def audits() -> int:
            return len([event for event in world.store.audit_events() if event["tool"] == "operator.release_join"])

        cases = [
            ("evidence", (movement, market, []), "A join mapping needs evidence digests."),
            ("retained", (movement, market, [missing]), "Join evidence is not retained."),
            ("distinct", (movement, movement, [member]), "A join does not collapse two identities into one."),
            ("scopes", (movement, same_scope, [member]), "A join needs two sealed releases in different scopes."),
            ("sealed", (movement, missing, [member]), "A join needs two sealed releases in different scopes."),
            ("bound", (movement, market, [other]), "Join evidence must belong to the two releases."),
        ]
        for name, args, message in cases:
            with self.subTest(name=name):
                before = audits()
                with self.assertRaises(Refusal) as caught:
                    authorize_join(
                        world.store,
                        left_digest=args[0],
                        right_digest=args[1],
                        evidence=args[2],
                        actor="operator.release",
                    )
                self.assertEqual(caught.exception.message, message)
                self.assertEqual(audits(), before)
                self.assertIsNone(world.store.find_join(args[0], args[1]))

        world.store.put_release(
            digest="sha256:" + "cd" * 32,
            scope="land.legal",
            manifest={"release_id": "ungraded", "scope": "land.legal", "members": [{"digest": member, "role": "result"}]},
            sealed_by="operator.release",
        )
        with self.assertRaises(Refusal) as ungraded:
            authorize_join(
                world.store,
                left_digest=movement,
                right_digest="sha256:" + "cd" * 32,
                evidence=[member],
                actor="operator.release",
            )
        self.assertIn("ungraded", str(ungraded.exception))

    def _two_results(self):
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
        left = world.store.retain_result(result, principal_id="operator.release")["digest"]
        right = world.store.retain_result(
            {"schema": "odsp.result.v1", "stations": [{"station_id": "B", "covariance_m2": [[1, 0, 0], [0, 1, 0], [0, 0, 1]]}]},
            principal_id="operator.release",
        )["digest"]
        return world, left, right

    def test_split_evidence_covers_both_releases_and_one_side_does_not(self) -> None:
        world, left_member, right_member = self._two_results()
        movement = self._sealed(world, left_member, "movement.logistics", "caravan.fixture")
        market = self._sealed(world, right_member, "market.risk", "tradewind.fixture")
        with self.assertRaises(Refusal) as one_side:
            authorize_join(
                world.store,
                left_digest=movement,
                right_digest=market,
                evidence=[left_member],
                actor="operator.release",
            )
        self.assertEqual(one_side.exception.code, RELEASE_EVIDENCE)
        self.assertEqual(one_side.exception.message, "Join evidence must belong to both releases.")
        self.assertIsNone(world.store.find_join(movement, market))
        self.assertFalse(any(event["tool"] == "operator.release_join" for event in world.store.audit_events()))
        authorized = authorize_join(
            world.store,
            left_digest=movement,
            right_digest=market,
            evidence=[right_member, left_member],
            actor="operator.release",
        )
        self.assertEqual(authorized["status"], "authorized")
        joined = join_releases(world.store, left_digest=market, right_digest=movement)
        self.assertEqual(joined["status"], "joined")
        self.assertEqual(set(joined["evidence"]), {left_member, right_member})
        stored = world.store._db.execute("SELECT left_digest, right_digest FROM release_joins").fetchone()
        self.assertEqual((stored["left_digest"], stored["right_digest"]), tuple(sorted((movement, market))))

    def test_a_swapped_join_cannot_insert_a_second_row(self) -> None:
        world, left_member, right_member = self._two_results()
        movement = self._sealed(world, left_member, "movement.logistics", "caravan.fixture")
        market = self._sealed(world, right_member, "market.risk", "tradewind.fixture")
        authorize_join(
            world.store,
            left_digest=movement,
            right_digest=market,
            evidence=[left_member, right_member],
            actor="operator.release",
        )
        real = world.store.find_join
        world.store.find_join = lambda *_args, **_kwargs: None  # type: ignore[method-assign]
        try:
            before = len(world.store.audit_events())
            with self.assertRaises(Refusal) as raced:
                authorize_join(
                    world.store,
                    left_digest=market,
                    right_digest=movement,
                    evidence=[left_member, right_member],
                    actor="operator.release",
                )
        finally:
            world.store.find_join = real  # type: ignore[method-assign]
        self.assertEqual(raced.exception.message, "That join is already authorized.")
        self.assertEqual(len(world.store.audit_events()), before)
        self.assertEqual(int(world.store._db.execute("SELECT COUNT(*) FROM release_joins").fetchone()[0]), 1)

    def test_join_and_activation_recheck_preconditions_inside_the_write(self) -> None:
        world, left_member, right_member = self._two_results()
        movement = self._sealed(world, left_member, "movement.logistics", "caravan.fixture")
        market = self._sealed(world, right_member, "market.risk", "tradewind.fixture")
        real_grade = release_mod.current_grade
        calls = {"n": 0}

        def high_then_missing(store, digest: str):
            calls["n"] += 1
            if calls["n"] <= 2:
                return "sealed"
            return None

        release_mod.current_grade = high_then_missing
        try:
            with self.assertRaises(Refusal) as ungraded:
                authorize_join(
                    world.store,
                    left_digest=movement,
                    right_digest=market,
                    evidence=[left_member, right_member],
                    actor="operator.release",
                )
        finally:
            release_mod.current_grade = real_grade
        self.assertIn("ungraded", str(ungraded.exception))
        self.assertGreaterEqual(calls["n"], 3)
        self.assertIsNone(world.store.find_join(movement, market))
        self.assertFalse(any(event["tool"] == "operator.release_join" for event in world.store.audit_events()))

        activate(
            world.store,
            scope="movement.logistics",
            digest=movement,
            minimum_grade="sealed",
            actor="operator.release",
        )
        second = self._sealed(world, left_member, "movement.logistics", "second.caravan")
        real_active = world.store.active_release
        seen = {"n": 0}

        def hide_then_show(scope: str):
            seen["n"] += 1
            if seen["n"] == 1:
                return None
            return real_active(scope)

        world.store.active_release = hide_then_show  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as raced:
                activate(
                    world.store,
                    scope="movement.logistics",
                    digest=second,
                    minimum_grade="sealed",
                    actor="operator.release",
                )
        finally:
            world.store.active_release = real_active  # type: ignore[method-assign]
        self.assertEqual(raced.exception.code, RELEASE_ACTIVE)
        self.assertGreaterEqual(seen["n"], 2)
        self.assertEqual(real_active("movement.logistics")["digest"], movement)

        closed_world, closed_member, _ignored = self._two_results()
        fresh = self._sealed(closed_world, closed_member, "movement.logistics", "closed.during.write")
        real_closed = closed_world.store.release_closed
        closed_calls = {"n": 0}

        def open_then_closed(_digest: str):
            closed_calls["n"] += 1
            if closed_calls["n"] == 1:
                return None
            return "superseded"

        closed_world.store.release_closed = open_then_closed  # type: ignore[method-assign]
        try:
            with self.assertRaises(Refusal) as closed:
                activate(
                    closed_world.store,
                    scope="movement.logistics",
                    digest=fresh,
                    minimum_grade="sealed",
                    actor="operator.release",
                )
        finally:
            closed_world.store.release_closed = real_closed  # type: ignore[method-assign]
        self.assertEqual(closed.exception.code, RELEASE_ACTIVE)
        self.assertGreaterEqual(closed_calls["n"], 2)
        self.assertIsNone(closed_world.store.active_release("movement.logistics"))

        grade_world, grade_member, _ignored = self._two_results()
        pending = self._sealed(grade_world, grade_member, "movement.logistics", "grade.during.write")
        grade_calls = {"n": 0}

        def attested_then_sealed(store, digest: str):
            grade_calls["n"] += 1
            if grade_calls["n"] == 1:
                return "attested"
            return "sealed"

        release_mod.current_grade = attested_then_sealed
        try:
            with self.assertRaises(Refusal) as grade:
                activate(
                    grade_world.store,
                    scope="movement.logistics",
                    digest=pending,
                    minimum_grade="attested",
                    actor="operator.release",
                )
        finally:
            release_mod.current_grade = real_grade
        self.assertEqual(grade.exception.code, "release_grade")
        self.assertGreaterEqual(grade_calls["n"], 2)
        self.assertIsNone(grade_world.store.active_release("movement.logistics"))

    def test_release_writes_roll_back_with_the_journal(self) -> None:
        world, member, _other = self._two_results()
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

        sealed = seal(world.store, body, actor="operator.release")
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
        activate(
            world.store,
            scope="movement.logistics",
            digest=sealed["digest"],
            minimum_grade="sealed",
            actor="operator.release",
        )
        nxt = _body(member, limits=["successor"])
        nxt["predecessor"] = sealed["digest"]
        successor = seal(world.store, nxt, actor="operator.release")
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                supersede(world.store, scope="movement.logistics", digest=successor["digest"], actor="operator.release")
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        self.assertIsNone(world.store.release_closed(sealed["digest"]))
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                recall(world.store, scope="movement.logistics", actor="operator.release")
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertEqual(world.store.active_release("movement.logistics")["digest"], sealed["digest"])
        market = self._sealed(world, member, "market.risk", "tradewind.fixture")
        world.store._db.execute(
            "CREATE TRIGGER deny_join BEFORE INSERT ON release_joins BEGIN SELECT RAISE(ABORT, 'injected'); END"
        )
        try:
            with self.assertRaises(Exception):
                authorize_join(
                    world.store,
                    left_digest=sealed["digest"],
                    right_digest=market,
                    evidence=[member],
                    actor="operator.release",
                )
        finally:
            world.store._db.execute("DROP TRIGGER deny_join")
        self.assertIsNone(world.store.find_join(sealed["digest"], market))
        self.assertFalse(any(event["tool"] == "operator.release_join" for event in world.store.audit_events()))
        world.store._append_jsonl = fail  # type: ignore[method-assign]
        try:
            with self.assertRaises(JournalError):
                authorize_join(
                    world.store,
                    left_digest=sealed["digest"],
                    right_digest=market,
                    evidence=[member],
                    actor="operator.release",
                )
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertIsNone(world.store.find_join(sealed["digest"], market))
        self.assertFalse(any(event["tool"] == "operator.release_join" for event in world.store.audit_events()))
