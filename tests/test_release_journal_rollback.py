# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Release lifecycle and serving use one rollback boundary for every event."""
from unittest.mock import patch

from odsp.release import recall, supersede
from odsp.store import JournalError, Store
from tests.support import OdspTest
from tests import test_release_serve as helpers


class ReleaseJournalRollbackTest(OdspTest):
    _member = helpers.ReleaseServeTest._member
    _activate = helpers.ReleaseServeTest._activate
    _successor = helpers.ReleaseServeTest._successor

    def test_recall_and_supersession_compensate_all_notifications(self):
        for operation in ('recall', 'supersede'):
            for failure in ('first_notification', 'later_notification', 'anchor', 'final_audit', 'commit'):
                with self.subTest(operation=operation, failure=failure):
                    world, member, sealed, *_ = self._activate()
                    store = world.store
                    for session in ('holder1', 'holder2'):
                        world.facade.call('capabilities_list', {'session': session})
                        store.record_release_retrieval(principal_id=world.facade.policy.principal_id,
                                                       session_id=session, digest=member)
                    successor = self._successor(world, member, sealed)['digest'] if operation == 'supersede' else None
                    def change():
                        if successor is None:
                            return recall(store, scope='movement.logistics', actor='operator.release')
                        return supersede(store, scope='movement.logistics', digest=successor, actor='operator.release')
                    before_sql = list(store._db.iterdump())
                    before_jsonl = store.jsonl_path.read_bytes()
                    before_anchor = store.anchor_path.read_bytes()
                    original_record = store._record_audit
                    calls = 0
                    def record(**kwargs):
                        nonlocal calls
                        calls += 1
                        result = original_record(**kwargs)
                        if calls == {'first_notification': 1, 'later_notification': 2, 'final_audit': 3}.get(failure):
                            raise OSError('injected after release audit')
                        return result
                    method = '_commit_audit' if failure == 'commit' else '_write_anchor' if failure == 'anchor' else '_record_audit'
                    effect = OSError('injected journal failure') if failure in ('commit', 'anchor') else record
                    with patch.object(store, method, side_effect=effect):
                        with self.assertRaises((OSError, JournalError)):
                            change()
                    self.assertEqual(list(store._db.iterdump()), before_sql)
                    self.assertEqual(store.jsonl_path.read_bytes(), before_jsonl)
                    self.assertEqual(store.anchor_path.read_bytes(), before_anchor)
                    self.assertFalse(store._db.in_transaction)
                    reopened = Store(store.root)
                    try:
                        self.assertTrue(reopened.journal_consistent())
                        self.assertEqual(reopened.active_release('movement.logistics')['digest'], sealed['digest'])
                        self.assertIsNone(reopened.release_closed(sealed['digest']))
                    finally:
                        reopened.close()
                    change()
                    self.assertTrue(store.journal_consistent())
                    notices = [n for n in store.release_notices() if n['session_id'] in ('holder1', 'holder2')]
                    self.assertEqual(len(notices), 2)
                    self.assertEqual({n['kind'] for n in notices}, {operation})

    def test_run_immediate_rolls_back_callback_events_and_optional_final_event(self):
        world, *_ = self._activate()
        store = world.store
        event = dict(principal_id='operator', kind='release', tool='test', code=None,
                     subject_digest=None, detail={'test': True})
        for final_event in (None, event):
            for failure in ('anchor', 'commit'):
                with self.subTest(final_event=final_event, failure=failure):
                    before_sql = list(store._db.iterdump())
                    before_jsonl = store.jsonl_path.read_bytes()
                    before_anchor = store.anchor_path.read_bytes()
                    def change():
                        store._record_audit(**event)
                        store._record_audit(**event)
                    method = '_write_anchor' if failure == 'anchor' else '_commit_audit'
                    with patch.object(store, method, side_effect=OSError('injected')):
                        with self.assertRaises((OSError, JournalError)):
                            store.run_immediate(change, lambda _: final_event)
                    self.assertEqual(list(store._db.iterdump()), before_sql)
                    self.assertEqual(store.jsonl_path.read_bytes(), before_jsonl)
                    self.assertEqual(store.anchor_path.read_bytes(), before_anchor)
                    self.assertTrue(store.journal_consistent())
