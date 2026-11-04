# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.canonical import digest_of
from odsp.instrument_contracts import accept_result
from odsp.instruments.logistics_records import CONTRACT, INSTRUMENT_ID, read_records, selector
from odsp.refusals import WORKER_FAILED, Refusal
from odsp.registry import default_registry
from tests.support import OdspTest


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


def _job(capture: dict) -> dict:
    return {
        "instrument_id": INSTRUMENT_ID,
        "parameters": {"read": "fixture"},
        "capture": capture,
        "input_digest": digest_of(capture),
    }


class LogisticsRecordsTest(OdspTest):
    def test_a_fixture_catalog_stays_synthetic_and_does_not_execute(self) -> None:
        capture = _catalog()
        produced = read_records(_job(capture))
        self.assertEqual(produced["record_count"], 2)
        self.assertEqual(produced["adapter_contract_commit"], CONTRACT)
        self.assertFalse(produced["authorizes_execution"])
        self.assertFalse(produced["live_endpoint"])
        self.assertTrue(produced["synthetic"])
        self.assertTrue(produced["needs_review"])
        dispatched = default_registry().get(INSTRUMENT_ID).execute({}, {"job": _job(capture)})
        self.assertEqual(dispatched["execution"], "in_process")
        self.assertEqual(dispatched["executed_by"], INSTRUMENT_ID)
        self.assertFalse(dispatched["authorizes_execution"])
        accepted = accept_result(
            produced,
            body={"instrument_id": INSTRUMENT_ID, "evidence_ids": [produced["input_digest"]], "parameters": {"read": "fixture"}},
            captures=[capture],
        )
        self.assertFalse(accepted["authorizes_execution"])

    def test_accept_result_refuses_an_authorizing_record(self) -> None:
        capture = _catalog()
        produced = read_records(_job(capture))
        produced["authorizes_execution"] = True
        with self.assertRaises(Refusal) as caught:
            accept_result(
                produced,
                body={"instrument_id": INSTRUMENT_ID, "evidence_ids": [digest_of(capture)], "parameters": {"read": "fixture"}},
                captures=[capture],
            )
        self.assertEqual(caught.exception.code, WORKER_FAILED)

    def test_a_live_endpoint_is_refused(self) -> None:
        capture = _catalog()
        capture["endpoint"] = "https://upstream.example/api/pilot/mcp"
        with self.assertRaises(ValueError) as caught:
            read_records(_job(capture))
        self.assertEqual(str(caught.exception), "live_endpoint_refused")

    def test_a_submit_selector_and_a_person_subject_are_refused(self) -> None:
        with self.assertRaises(ValueError) as submit:
            selector({"kind": "compute", "jobId": "job-1", "include": "submit"})
        self.assertEqual(str(submit.exception), "invalid_selector")
        capture = _catalog()
        capture["subject_class"] = "person"
        with self.assertRaises(ValueError) as person:
            read_records(_job(capture))
        self.assertEqual(str(person.exception), "person_field_refused")

    def test_accept_result_refuses_a_live_endpoint_flag(self) -> None:
        capture = _catalog()
        produced = read_records(_job(capture))
        produced["live_endpoint"] = True
        with self.assertRaises(Refusal) as caught:
            accept_result(
                produced,
                body={"instrument_id": INSTRUMENT_ID, "evidence_ids": [digest_of(capture)], "parameters": {"read": "fixture"}},
                captures=[capture],
            )
        self.assertEqual(caught.exception.code, WORKER_FAILED)

    def test_a_live_key_without_a_url_is_refused(self) -> None:
        capture = _catalog()
        capture["token"] = "local-secret"
        with self.assertRaises(ValueError) as caught:
            read_records(_job(capture))
        self.assertEqual(str(caught.exception), "live_endpoint_refused")

    def test_a_url_outside_the_live_keys_is_refused(self) -> None:
        capture = _catalog()
        capture["fixture"]["remark"] = "https://upstream.example/api"
        with self.assertRaises(ValueError) as caught:
            read_records(_job(capture))
        self.assertEqual(str(caught.exception), "live_endpoint_refused")

    def test_an_authorizing_catalog_is_refused(self) -> None:
        capture = _catalog()
        capture["fixture"]["capabilities"]["executionAuthorized"] = True
        with self.assertRaises(ValueError) as caught:
            read_records(_job(capture))
        self.assertEqual(str(caught.exception), "authorizes_execution")

    def test_catalog_implementations_must_be_a_list(self) -> None:
        capture = _catalog()
        capture["fixture"]["capabilities"]["implementations"] = {"capabilityId": "a"}
        with self.assertRaises(ValueError) as caught:
            read_records(_job(capture))
        self.assertEqual(str(caught.exception), "invalid_catalog")

    def test_person_keys_come_from_screening(self) -> None:
        from odsp.instruments import logistics_records
        from odsp.screening import PERSON_KEYS

        self.assertIs(logistics_records.PERSON_KEYS, PERSON_KEYS)
        capture = _catalog()
        capture["fixture"]["email"] = "a@b.example"
        with self.assertRaises(ValueError) as caught:
            read_records(_job(capture))
        self.assertEqual(str(caught.exception), "person_field_refused")
