# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import io
from contextlib import redirect_stderr

from odsp.canonical import digest_of
from odsp.instruments.logistics_records import read_records
from odsp.operator import main
from odsp.refusals import RELEASE_EVIDENCE, RELEASE_UNSEALED, Refusal
from odsp.release import authorize_join, join_releases, seal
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
