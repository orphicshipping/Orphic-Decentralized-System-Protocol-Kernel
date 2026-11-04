# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path

from odsp.canonical import canonical_bytes, sha256_digest
from odsp.intake import check_freshness, check_schema, drift_hold, ingest_gnss_file, ingest_raster_scene, register_source
from tests.support import OdspTest

_ROOT = Path(__file__).resolve().parents[1]


def _gnss() -> dict:
    return {
        "schema": "odsp.gnss_rtk_capture.v1",
        "capture_type": "geo.gnss_rtk",
        "source_identity": "base-7",
        "subject_class": "infrastructure",
        "crs": "EPSG:32618",
        "epoch": "2026-10-01T00:00:00Z",
        "points": [
            {
                "point_id": "P1",
                "fix": "fixed",
                "coordinates": [500000.0, 4500000.0, 10.0],
                "covariance_enu_m2": [[0.25, 0.0, 0.0], [0.0, 0.25, 0.0], [0.0, 0.0, 0.25]],
            }
        ],
    }


class IntakeTest(OdspTest):
    def test_gnss_and_raster_flows_with_freshness_and_drift_hold(self) -> None:
        gnss = register_source(
            {
                "source_id": "base-7",
                "rights": "operator_supplied",
                "collection_method": "offline_file",
                "schema": "odsp.gnss_rtk_capture.v1",
                "freshness_policy": {"max_age_seconds": 86400},
            }
        )
        self.assertFalse(gnss["authorizes_admission"])
        payload = _gnss()
        self.assertTrue(check_schema(gnss, payload)["schema_ok"])
        self.assertTrue(check_freshness(gnss, "2026-10-01T00:00:00Z", now="2026-10-01T12:00:00Z")["fresh"])
        self.assertFalse(check_freshness(gnss, "2026-09-01T00:00:00Z", now="2026-10-01T00:00:00Z")["fresh"])
        receipt = ingest_gnss_file(canonical_bytes(payload), gnss, now="2026-10-01T12:00:00Z")
        self.assertFalse(receipt["admitted"])
        self.assertEqual(receipt["receipt"], sha256_digest(canonical_bytes(payload)))
        hold = drift_hold(gnss, baseline=10.0, observed=10.4, limit=0.1)
        self.assertEqual(hold["status"], "quarantine")
        self.assertFalse(hold["authorizes_admission"])
        raster = register_source(
            {
                "source_id": "synthetic-yard",
                "rights": "synthetic",
                "collection_method": "offline_file",
                "schema": "gsc.rs-scene-request.v1",
                "freshness_policy": {"max_age_seconds": 172800},
            }
        )
        raw = (_ROOT / "tests/fixtures/pilot/spatial/scene-request.json").read_bytes()
        scene = ingest_raster_scene(raw, raster, now="2026-09-02T00:00:00Z")
        self.assertEqual(scene["capture_type"], "geo.raster_scene")
        self.assertFalse(scene["executed_worker"])
        bad = json.loads(raw)
        bad["spatial"]["entity"]["kind"] = "person"
        with self.assertRaises(Exception) as caught:
            ingest_raster_scene(json.dumps(bad).encode(), raster, now="2026-09-02T00:00:00Z")
        self.assertEqual(getattr(caught.exception, "code", None), "domain_forbidden")

    def test_malformed_stale_and_drifted_payloads_are_refusals(self) -> None:
        gnss = register_source(
            {
                "source_id": "base-7",
                "rights": "operator_supplied",
                "collection_method": "offline_file",
                "schema": "odsp.gnss_rtk_capture.v1",
                "freshness_policy": {"max_age_seconds": 86400},
            }
        )
        nan = ingest_gnss_file(b'{"epoch": NaN}', gnss, now="2026-10-01T12:00:00Z")
        self.assertEqual(nan["status"], "refused")
        self.assertEqual(nan["code"], "invalid_argument")
        self.assertFalse(nan["authorizes_admission"])
        self.assertFalse(nan["admitted"])
        shape = ingest_gnss_file(b"[1, 2]", gnss, now="2026-10-01T12:00:00Z")
        self.assertEqual(shape["code"], "invalid_argument")
        stale = ingest_gnss_file(canonical_bytes(_gnss()), gnss, now="2026-10-05T00:00:00Z")
        self.assertEqual(stale["code"], "freshness_hold")
        self.assertFalse(stale["admitted"])
        drifted = ingest_gnss_file(
            canonical_bytes(_gnss()),
            gnss,
            now="2026-10-01T12:00:00Z",
            baseline=10.0,
            observed=10.4,
            drift_limit=0.1,
        )
        self.assertEqual(drifted["status"], "quarantine")
        self.assertEqual(drifted["reason"], "drift")
        self.assertFalse(drifted["admitted"])
        raster = register_source(
            {
                "source_id": "synthetic-yard",
                "rights": "synthetic",
                "collection_method": "offline_file",
                "schema": "gsc.rs-scene-request.v1",
                "freshness_policy": {"max_age_seconds": 172800},
            }
        )
        raw = json.loads((_ROOT / "tests/fixtures/pilot/spatial/scene-request.json").read_text(encoding="utf-8"))
        pretty = json.dumps(raw, indent=2).encode()
        scene = ingest_raster_scene(pretty, raster, now="2026-09-02T00:00:00Z")
        self.assertEqual(scene["receipt"], sha256_digest(canonical_bytes(raw)))
        self.assertNotEqual(scene["receipt"], sha256_digest(pretty))
