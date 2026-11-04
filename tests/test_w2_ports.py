# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.control_checks import compare_series
from odsp.domain_read import describe, read_record
from odsp.shape import NET_TOOLS, select_fields, shape, shape_json, shape_schema
from tests.support import OdspTest


class W2PortTest(OdspTest):
    def test_shape_refuses_nan_and_pages_an_artifact(self) -> None:
        shape_json({"selector": ["stations", 0], "limit": 1})
        with self.assertRaises(ValueError):
            shape_json({"value": float("nan")})
        document = {"stations": [{"station_id": "A"}, {"station_id": "B"}]}
        self.assertEqual(select_fields(document, ["stations"], offset=1, limit=1), [{"station_id": "B"}])
        self.assertEqual(NET_TOOLS["net_compare"], "compare")
        schema = {
            "type": "object",
            "properties": {"artifact": {"type": "string", "minLength": 1, "maxLength": 80}},
            "required": ["artifact"],
            "additionalProperties": False,
        }
        shape_schema(schema)
        shape({"artifact": "station-a"}, schema)
        with self.assertRaises(ValueError):
            shape_schema({"type": "object", "patternProperties": {}})
        with self.assertRaises(Exception):
            shape({"artifact": "station-a", "checkout": "/tmp"}, schema)

    def test_control_compare_keeps_the_timestamp_grid(self) -> None:
        left = [{"t": 0.0, "v": 1.0}, {"t": 1.0, "v": 2.0}]
        right = [{"t": 0.0, "v": 1.0}, {"t": 1.0, "v": 2.1}]
        self.assertEqual(compare_series(left, right, atol=0.2)["status"], "PASS")
        self.assertEqual(compare_series(left, right, atol=0.0)["status"], "FAIL")
        shifted = [{"t": 0.0, "v": 1.0}, {"t": 2.0, "v": 2.0}]
        self.assertEqual(compare_series(left, shifted, atol=1.0)["status"], "INDETERMINATE")

    def test_domain_read_keeps_gis_and_metrology_only(self) -> None:
        self.assertEqual(describe()["authorizes_execution"], False)
        gis = read_record("gis", {"schema": "ciw.geomatics-record.v1", "crs": "EPSG:32618"})
        self.assertEqual(gis["record"]["crs"], "EPSG:32618")
        metrology = read_record(
            "metrology",
            {
                "schema": "ciw.metrology-case.v1",
                "profile": "sampled-plane.v1",
                "reference": "plate-a",
                "points_m": [[0, 0, 0]],
            },
        )
        self.assertEqual(metrology["record"]["authority"]["actuation"], "not_permitted")
        with self.assertRaises(Exception) as caught:
            read_record("finance", {"schema": "ciw.metrology-case.v1"})
        self.assertEqual(getattr(caught.exception, "code", None), "domain_forbidden")
