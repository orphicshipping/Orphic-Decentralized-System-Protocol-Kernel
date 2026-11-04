# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.canonical import digest_of
from odsp.instruments.logistics_records import read_records
from odsp.operator import main
from odsp.release import authorize_join, join_releases, seal
from odsp.surface import TOOLS
from tests.support import OdspTest, write_policy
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
        denied = write_policy(world.root, "operator.other", ["plan.admit"])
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
        self.assertNotIn("release_join", TOOLS)
