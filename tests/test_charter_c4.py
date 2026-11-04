# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import base64
import json

from odsp.intake import interpret_offline
from odsp.refusals import DOMAIN_FORBIDDEN, Refusal
from tests.support import OdspTest


def _opcua(*, status_code: int, value: float | None) -> dict:
    return {
        "protocol": "opcua.scalar.v1",
        "observation": {
            "node_id": "ns=2;s=Temp",
            "datatype": "Double",
            "value": value,
            "unit": "K",
            "status_code": status_code,
            "source_timestamp": None,
            "server_timestamp": None,
        },
    }


def _mqtt(message_type: str = "observation") -> dict:
    payload = json.dumps(
        {
            "schema": "odsp.scalar-observation.v1",
            "value": 1.5,
            "unit": "K",
            "observed_at": "2026-10-01T00:00:00Z",
        },
        separators=(",", ":"),
    ).encode("utf-8")
    return {
        "protocol": "mqtt.scalar-observation.v1",
        "observation": {
            "message_type": message_type,
            "topic": "plant/temperature",
            "qos": 0,
            "retain": False,
            "duplicate": False,
            "payload_b64": base64.b64encode(payload).decode("ascii"),
        },
    }


class CharterIntakeTest(OdspTest):
    def test_bad_opcua_value_is_withheld_and_live_connection_is_refused(self) -> None:
        bad = interpret_offline(_opcua(status_code=2 << 30, value=12.5))
        self.assertEqual(bad["status"], "ok")
        self.assertIsNone(bad["interpreted"]["value"])
        self.assertEqual(bad["interpreted"]["reported_quality"], "bad")
        self.assertFalse(bad["interpreted"]["reported_quality_verified"])
        self.assertFalse(bad["interpreted"]["reported_value_available"])
        self.assertEqual(bad["record"]["observation"]["value"], 12.5)
        self.assertFalse(bad["authorizes_execution"])
        self.assertFalse(bad["authorizes_state_admission"])
        self.assertFalse(bad["live_source_read"])
        reserved = interpret_offline(_opcua(status_code=3 << 30, value=12.5))
        self.assertIsNone(reserved["interpreted"]["value"])
        uncertain = interpret_offline(_opcua(status_code=1 << 30, value=12.5))
        self.assertEqual(uncertain["interpreted"]["value"], 12.5)
        self.assertEqual(uncertain["interpreted"]["reported_quality"], "uncertain")
        live = interpret_offline({"protocol": "live_connection"})
        self.assertEqual(live["status"], "refused")
        self.assertEqual(live["reason"], "unsupported_intake_protocol")
        self.assertIn("live_connection", live["unsupported"])
        self.assertFalse(live["live_source_read"])
        self.assertFalse(live["authorizes_execution"])
        control = interpret_offline(_mqtt("command"))
        self.assertEqual(control["status"], "refused")
        self.assertEqual(control["reason"], "intake_control_message_refused")
        self.assertFalse(control["authorizes_execution"])
        observation = interpret_offline(_mqtt())
        self.assertEqual(observation["status"], "ok")
        self.assertFalse(observation["interpreted"]["delivery_claims_verified"])
        with self.assertRaises(Refusal) as caught:
            interpret_offline({"protocol": "opcua.scalar.v1", "subject_class": "person"})
        self.assertEqual(caught.exception.code, DOMAIN_FORBIDDEN)
