# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Transaction-wide filesystem compensation and retained receipt consistency."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from odsp.store import JournalError, Store
from tests.support import CAPTURE


class JournalRollbackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / 'store'
        self.store = Store(self.root)
        self.addCleanup(self.store.close)

    def retain(self, payload, *, operator_id, audit=False):
        from odsp.canonical import canonical_bytes, sha256_digest
        from odsp.records import validate_observation
        cleaned = validate_observation(payload)
        body = canonical_bytes(cleaned)
        return self.store._retain_blob(
            digest=sha256_digest(body), body=body, kind="observation",
            schema=cleaned["schema"], capture_type=cleaned["capture_type"],
            bound_principal=None, retained_by=operator_id,
            audit_principal=operator_id if audit else None,
        )

    def state(self):
        def contents(path):
            return path.read_bytes() if path.exists() else None
        return (self.store.audit_events(), contents(self.store.jsonl_path), contents(self.store.anchor_path))

    def event(self):
        return dict(principal_id='operator', kind='review', tool='test', code=None,
                    subject_digest=None, detail={'marker': 'test'})

    def assert_consistent_reopened(self):
        self.assertTrue(self.store.journal_consistent())
        reopened = Store(self.root)
        try:
            self.assertTrue(reopened.journal_consistent())
            self.assertEqual(reopened.audit_events(), self.store.audit_events())
        finally:
            reopened.close()

    def test_anchor_failure_restores_empty_and_existing_journal(self):
        for existing in (False, True):
            for direct in (False, True):
                with self.subTest(existing=existing, direct=direct):
                    if existing:
                        self.store.audit(**self.event())
                    before = self.state()
                    with patch.object(self.store, '_write_anchor', side_effect=OSError('anchor failure')):
                        with self.assertRaises(JournalError):
                            if direct:
                                self.store.audit(**self.event())
                            else:
                                self.store._commit_with_audit(lambda: None,
                                    **{k: v for k, v in self.event().items() if k != 'detail'},
                                    detail_of=lambda _: {'marker': 'test'})
                    self.assertEqual(self.state(), before)
                    self.assertFalse(self.store._db.in_transaction)
                    self.assert_consistent_reopened()

    def test_all_callback_appends_roll_back_on_later_failure(self):
        self.store.audit(**self.event())
        for point in ('first_notification', 'later_notification', 'final_audit', 'commit'):
            with self.subTest(point=point):
                before = self.state()
                calls = 0
                record = self.store._record_audit
                def append(**kwargs):
                    nonlocal calls
                    calls += 1
                    result = record(**kwargs)
                    if calls == {'first_notification': 1, 'later_notification': 2, 'final_audit': 3}.get(point):
                        raise OSError('injected after append')
                    return result
                def change():
                    self.store._record_audit(**self.event())
                    self.store._record_audit(**self.event())
                with patch.object(self.store, '_record_audit', side_effect=append):
                    with patch.object(self.store, '_commit_audit', side_effect=OSError('commit failure')):
                        with self.assertRaises((OSError, JournalError)):
                            self.store._commit_with_audit(change,
                                **{k: v for k, v in self.event().items() if k != 'detail'},
                                detail_of=lambda _: {'marker': 'final'})
                self.assertEqual(self.state(), before)
                self.assert_consistent_reopened()

    def test_failed_retain_removes_receipt_and_retry_uses_new_actor(self):
        for failure in ('_append_jsonl', '_write_anchor', '_commit_audit'):
            with self.subTest(failure=failure):
                payload = {**CAPTURE, 'source_identity': 'test' + failure}
                before = self.state()
                receipts_before = {p.name: p.read_bytes() for p in (self.root / 'receipts').iterdir()}
                with patch.object(self.store, failure, side_effect=OSError('failure')):
                    with self.assertRaises(JournalError):
                        self.retain(payload, operator_id='first', audit=True)
                self.assertEqual({p.name: p.read_bytes() for p in (self.root / 'receipts').iterdir()}, receipts_before)
                self.assertEqual(self.state(), before)
                result = self.retain(payload, operator_id='retry', audit=True)
                digest = result['digest']
                self.assertEqual(result['receipt'], self.store.read_receipt(digest))
                self.assertEqual(self.store.artifact_row(digest)['retained_by'], 'retry')
                self.assert_consistent_reopened()

    def test_partial_anchor_write_restores_exact_prior_bytes(self):
        self.store.audit(**self.event())
        before = self.state()
        def partial(*args):
            self.store.anchor_path.write_bytes(b'{"partial":')
            raise OSError('partial anchor')
        with patch.object(self.store, '_write_anchor', side_effect=partial):
            with self.assertRaises(JournalError):
                self.store.audit(**self.event())
        self.assertEqual(self.state(), before)
        self.assert_consistent_reopened()

    def test_compensation_keeps_cross_connection_writer_locked(self):
        import sqlite3
        self.store.audit(**self.event())
        observer = sqlite3.connect(self.store.db_path, timeout=0)
        self.addCleanup(observer.close)
        restore = self.store._restore_anchor
        def inspect(prior):
            with self.assertRaisesRegex(sqlite3.OperationalError, 'locked'):
                observer.execute('BEGIN IMMEDIATE')
            restore(prior)
        with patch.object(self.store, '_restore_anchor', side_effect=inspect):
            with patch.object(self.store, '_commit_audit', side_effect=OSError('commit')):
                with self.assertRaises(JournalError):
                    self.store.audit(**self.event())
        observer.execute('BEGIN IMMEDIATE')
        observer.rollback()
        self.assert_consistent_reopened()

    def test_legacy_orphan_receipt_is_replaced_only_by_successful_retry(self):
        from odsp.canonical import canonical_bytes, sha256_digest
        from odsp.records import validate_observation
        payload = {**CAPTURE, 'source_identity': 'orphan'}
        digest = sha256_digest(canonical_bytes(validate_observation(payload)))
        path = self.store.receipt_path(digest)
        original = canonical_bytes({'schema': 'odsp.receipt.v1', 'payload_digest': digest,
                                    'retained_by': 'aborted', 'retained_at': 'old', 'kind': 'observation'})
        path.write_bytes(original)
        with patch.object(self.store, '_commit_audit', side_effect=OSError('commit')):
            with self.assertRaises(JournalError):
                self.retain(payload, operator_id='failed-retry', audit=True)
        self.assertEqual(path.read_bytes(), original)
        self.assertIsNone(self.store.artifact_row(digest))
        result = self.retain(payload, operator_id='successful-retry', audit=True)
        self.assertEqual(result['receipt'], self.store.read_receipt(digest))
        self.assertEqual(self.store.read_receipt(digest)['retained_by'], 'successful-retry')
        self.assertEqual(self.store.artifact_row(digest)['retained_by'], 'successful-retry')
        before = path.read_bytes()
        with patch.object(self.store, '_commit_audit', side_effect=OSError('replay commit')):
            with self.assertRaises(JournalError):
                self.retain(payload, operator_id='another', audit=True)
        self.assertEqual(path.read_bytes(), before)
        self.assert_consistent_reopened()

    def test_receipt_publication_failure_rolls_back_audited_and_unaudited_retain(self):
        for audited in (False, True):
            with self.subTest(audited=audited):
                before = self.state()
                write = self.store._write_receipt
                def fail_after_write(*args):
                    write(*args)
                    raise OSError('receipt publication interrupted')
                with patch.object(self.store, '_write_receipt', side_effect=fail_after_write):
                    with self.assertRaises(OSError):
                        self.retain(CAPTURE, operator_id='first', audit=audited)
                self.assertEqual(list((self.root / 'receipts').iterdir()), [])
                self.assertEqual(self.store._db.execute('SELECT COUNT(*) FROM artifacts').fetchone()[0], 0)
                self.assertEqual(self.state(), before)
                self.assertFalse(self.store._db.in_transaction)
