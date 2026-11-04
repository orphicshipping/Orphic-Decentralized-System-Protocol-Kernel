# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.canonical import digest_of
from odsp.instruments.band_index import index_capture
from odsp.instruments.cloud_qa import summarize
from odsp.instruments.epoch_change import detect
from odsp.metrology_case import validate_metrology_case
from odsp.ply_points import PlyRejected, load_ply_ascii
from odsp.records import gnss_crs_allowed, validate_gnss_rtk, validate_point_cloud, validate_raster
from tests.support import OdspTest

_PLY = """ply
format ascii 1.0
element vertex 2
property float x
property float y
property float z
end_header
0 0 0
2 0 0
"""


def _gnss(crs: str, east: float) -> dict:
    return validate_gnss_rtk(
        {
            "schema": "odsp.gnss_rtk_capture.v1",
            "capture_type": "geo.gnss_rtk",
            "source_identity": "base-7",
            "subject_class": "infrastructure",
            "crs": crs,
            "epoch": "2026-10-01T00:00:00Z",
            "pdop": 1.2,
            "hdop": 0.8,
            "satellite_count": 12,
            "baseline_m": 4.0,
            "points": [
                {
                    "point_id": "P1",
                    "fix": "fixed",
                    "coordinates": [east, 0.0, 1.0],
                    "covariance_enu_m2": [[0.25, 0.0, 0.0], [0.0, 0.25, 0.0], [0.0, 0.0, 0.25]],
                }
            ],
        }
    )


class GeoExtendTest(OdspTest):
    def test_utm_and_crs_declaration(self) -> None:
        self.assertTrue(gnss_crs_allowed("EPSG:32618"))
        self.assertTrue(gnss_crs_allowed("LOCAL:ENU"))
        self.assertFalse(gnss_crs_allowed("EPSG:32600"))
        capture = _gnss("EPSG:32618", 1.0)
        declared = validate_gnss_rtk(
            {
                **capture,
                "crs_declaration": {
                    "id": "EPSG:32618",
                    "definition_ref": "sha256:" + ("ab" * 32),
                    "datum_ref": "sha256:" + ("cd" * 32),
                    "axis_order": ["easting", "northing"],
                    "coordinate_epoch": None,
                },
            }
        )
        self.assertEqual(declared["crs_declaration"]["axis_order"], ["easting", "northing"])
        self.assertEqual(capture["satellite_count"], 12)

    def test_epoch_change_flags_a_large_shift(self) -> None:
        before = _gnss("EPSG:3857", 0.0)
        after = _gnss("EPSG:3857", 5.0)
        result = detect(
            {
                "instrument_id": "geo.epoch_change@1.0.0",
                "parameters": {"confidence": "0.95"},
                "before": before,
                "after": after,
                "before_digest": digest_of(before),
                "after_digest": digest_of(after),
            }
        )
        self.assertTrue(result["needs_review"])
        self.assertTrue(result["points"][0]["significant"])
        self.assertEqual(result["points"][0]["displacement_m"][0], 5.0)

    def test_ndvi_and_cloud_bounds_and_ply(self) -> None:
        raster = validate_raster(
            {
                "schema": "odsp.raster_capture.v1",
                "capture_type": "geo.raster",
                "source_identity": "scene-1",
                "subject_class": "imagery",
                "crs": "EPSG:32618",
                "epoch": "2026-10-01T00:00:00Z",
                "sensor": "vnir",
                "red": [0.2, 0.2],
                "nir": [0.6, 0.2],
            }
        )
        indexed = index_capture(
            {
                "instrument_id": "geo.band_index@1.0.0",
                "parameters": {"index": "ndvi"},
                "capture": raster,
                "input_digest": digest_of(raster),
            }
        )
        self.assertAlmostEqual(indexed["values"][0], 0.5)
        self.assertAlmostEqual(indexed["values"][1], 0.0)
        cloud = validate_point_cloud(
            {
                "schema": "odsp.point_cloud.v1",
                "capture_type": "geo.point_cloud",
                "source_identity": "scan-1",
                "subject_class": "asset",
                "crs": "EPSG:3857",
                "epoch": "2026-10-01T00:00:00Z",
                "points": [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0]],
            }
        )
        summary = summarize(
            {
                "instrument_id": "geo.cloud_qa@1.0.0",
                "parameters": {"qa": "bounds"},
                "capture": cloud,
                "input_digest": digest_of(cloud),
            }
        )
        self.assertEqual(summary["count"], 2)
        self.assertEqual(summary["max_m"][0], 2.0)
        self.assertIsNone(summary["density_per_m3"])
        self.assertEqual(load_ply_ascii(_PLY), [[0.0, 0.0, 0.0], [2.0, 0.0, 0.0]])
        with self.assertRaises(PlyRejected):
            load_ply_ascii("not ply")
        case = validate_metrology_case(
            {
                "schema": "ciw.metrology-case.v1",
                "profile": "sampled-plane.v1",
                "reference": "plate-a",
                "points_m": [[0, 0, 1], [1, 0, 1]],
            }
        )
        self.assertEqual(case["authority"]["actuation"], "not_permitted")
