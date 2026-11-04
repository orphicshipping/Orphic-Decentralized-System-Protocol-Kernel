# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deterministic interleavings through independent SQLite connections."""
from odsp.refusals import RELEASE_STALE, RELEASE_UNBOUND, Refusal
from odsp.release import activate, affected_digests, recall, seal, supersede
from odsp.store import Store
from odsp.surface import READ_TOOLS
from tests.support import CAPTURE, OdspTest
from tests.test_release import _body
from tests import test_release_serve as helpers


class ReleaseRaceRegressionTest(OdspTest):
    _activate = helpers.ReleaseServeTest._activate
    _member = helpers.ReleaseServeTest._member

    def test_close_during_every_read_refuses_existing_and_new_session(self):
        for name in sorted(READ_TOOLS):
            for pinned in (False, True):
                for operation in ("recall", "supersede"):
                    with self.subTest(tool=name, pinned=pinned, operation=operation):
                        world, member, sealed, evidence, left, right, review = self._activate()
                        arguments = helpers.ReleaseServeTest._read_calls(self, evidence, left, right, review)[name]
                        if pinned:
                            world.facade.call("capabilities_list", {"session": "reader"})
                        successor = None
                        if operation == "supersede":
                            successor = helpers.ReleaseServeTest._successor(self, world, member, sealed)["digest"]
                        other = Store(world.store.root)
                        real = getattr(world.facade, f"_tool_{name}")
                        def handler(arguments):
                            result = real(arguments)
                            if operation == "recall":
                                recall(other, scope="movement.logistics", actor="operator.release")
                            else:
                                supersede(other, scope="movement.logistics", digest=successor, actor="operator.release")
                            return result
                        setattr(world.facade, f"_tool_{name}", handler)
                        try:
                            with self.assertRaises(Refusal) as caught:
                                world.facade.call(name, {**arguments, "session": "reader"})
                        finally:
                            other.close()
                        self.assertEqual(caught.exception.code, RELEASE_STALE)
                        row = world.store.release_session("reader")
                        self.assertEqual(row["digest"], sealed["digest"])
                        self.assertEqual(row["status"], "stale")
                        self.assertEqual(row["successor"], successor)

    def test_foreign_pin_during_handler_or_before_transaction_is_refused(self):
        for boundary in ('handler', 'transaction', 'no_release'):
            with self.subTest(boundary=boundary):
                world, _, sealed, *_ = self._activate()
                other = Store(world.store.root)
                pointer = other.active_release('movement.logistics')
                if boundary == 'no_release':
                    recall(other, scope='movement.logistics', actor='operator.release')
                def foreign_pin():
                    other.pin_release_session(
                        session_id='reader', principal_id='other.principal',
                        digest=sealed['digest'], release_id=sealed['release_id'],
                        grade='sealed', activated_at=pointer['activated_at'])
                if boundary != 'transaction':
                    real = world.facade._tool_capabilities_list
                    def handler(arguments):
                        result = real(arguments)
                        foreign_pin()
                        return result
                    world.facade._tool_capabilities_list = handler
                else:
                    real_transaction = world.store.run_immediate
                    def transaction(change, audit_of=None):
                        foreign_pin()
                        return real_transaction(change, audit_of)
                    world.store.run_immediate = transaction
                try:
                    with self.assertRaises(Refusal) as caught:
                        world.facade.call('capabilities_list', {'session': 'reader'})
                finally:
                    other.close()
                self.assertEqual(caught.exception.code, RELEASE_UNBOUND)
                self.assertEqual(world.store.release_session('reader')['principal_id'], 'other.principal')
                rows = world.store._db.execute(
                    'SELECT * FROM release_retrievals WHERE principal_id = ?',
                    (world.facade.policy.principal_id,)).fetchall()
                self.assertEqual(rows, [])

    def test_transitive_lineage_and_holder_notices_are_order_independent(self):
        for reverse in (False, True):
            for operation in ('recall', 'supersede'):
                with self.subTest(reverse=reverse, operation=operation):
                    world, result = self._member()
                    evidence = world.store.retain_observation(CAPTURE, operator_id='operator.local')['digest']
                    transform = 'sha256:' + 'e' * 64
                    body = _body(result)
                    body['members'].append({'digest': evidence, 'role': 'evidence'})
                    body['lineage'] = [
                        {'identity': result, 'inputs': [transform]},
                        {'identity': transform, 'inputs': [evidence]},
                    ]
                    if reverse:
                        body['lineage'].reverse()
                    sealed = seal(world.store, body, actor='operator.release')
                    self.assertEqual(affected_digests(body, sealed['digest']),
                                     {result, transform, evidence, sealed['digest']})
                    activate(world.store, scope='movement.logistics', digest=sealed['digest'],
                             minimum_grade='sealed', actor='operator.release')
                    world.store.record_release_retrieval(
                        principal_id='upstream.holder', session_id='', digest=evidence)
                    successor = None
                    if operation == 'recall':
                        recall(world.store, scope='movement.logistics', actor='operator.release')
                    else:
                        nxt = _body(result, limits=['successor'])
                        nxt['predecessor'] = sealed['digest']
                        successor = seal(world.store, nxt, actor='operator.release')['digest']
                        supersede(world.store, scope='movement.logistics', digest=successor, actor='operator.release')
                    notices = [n for n in world.store.release_notices() if n['principal_id'] == 'upstream.holder']
                    self.assertEqual(len(notices), 1)
                    self.assertEqual(notices[0]['digest'], evidence)
                    self.assertEqual(notices[0]['kind'], operation)
                    self.assertEqual(notices[0]['successor'], successor)

    def test_same_principal_cannot_switch_session_release_during_handler(self):
        world, member, sealed, *_ = self._activate()
        body = _body(member)
        body["scope"] = "market.risk"
        second = seal(world.store, body, actor="operator.release")
        activate(world.store, scope="market.risk", digest=second["digest"],
                 minimum_grade="sealed", actor="operator.release")
        other = Store(world.store.root)
        pointer = other.active_release("market.risk")
        real = world.facade._tool_capabilities_list
        def handler(arguments):
            result = real(arguments)
            other.pin_release_session(
                session_id="reader", principal_id=world.facade.policy.principal_id,
                digest=second["digest"], release_id=second["release_id"],
                grade="sealed", activated_at=pointer["activated_at"])
            return result
        world.facade._tool_capabilities_list = handler
        try:
            with self.assertRaises(Refusal) as caught:
                world.facade.call("capabilities_list", {
                    "session": "reader", "release_scope": "movement.logistics"})
        finally:
            other.close()
        self.assertEqual(caught.exception.code, RELEASE_STALE)
        self.assertEqual(world.store.release_session("reader")["digest"], second["digest"])
        self.assertEqual(world.store._db.execute(
            "SELECT COUNT(*) FROM release_retrievals WHERE session_id = 'reader'").fetchone()[0], 0)
