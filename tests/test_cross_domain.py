# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.refusals import BINDING_REJECTED, MISSING_GRANT
from tests.support import OdspTest

_SCENE = "geo.scene_control@1.0.0"
_INSTRUMENTS = [
    "physical.covariance_propagate@1.0.1",
    "geo.crs_reproject@1.0.0",
    "geo.control_reconcile@1.0.1",
    "geo.epoch_change@1.0.0",
    "geo.band_index@1.0.0",
    "geo.cloud_qa@1.0.0",
    _SCENE,
]


def _raster() -> dict:
    return {
        "schema": "odsp.raster_capture.v1",
        "capture_type": "geo.raster",
        "source_identity": "scene-1",
        "subject_class": "imagery",
        "crs": "EPSG:32618",
        "epoch": "2026-10-01T00:00:00Z",
        "sensor": "vnir",
        "red": [0.2],
        "nir": [0.6],
    }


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
                "coordinates": [500000.0, 4_000_000.0, 10.0],
                "covariance_enu_m2": [[0.25, 0.0, 0.0], [0.0, 0.25, 0.0], [0.0, 0.0, 0.25]],
            }
        ],
    }


class CrossDomainTest(OdspTest):
    def test_cross_domain_plan_requires_retained_inputs_and_the_grant(self) -> None:
        world = self.world(instruments=_INSTRUMENTS)
        raster_id = world.store.retain_observation(_raster(), operator_id="operator.local")["digest"]
        gnss_id = world.store.retain_observation(_gnss(), operator_id="operator.local")["digest"]
        created = world.facade.call(
            "plan_create",
            {
                "instrument_id": _SCENE,
                "evidence_ids": [raster_id, gnss_id],
                "parameters": {"bind": "retained"},
            },
        )
        self.assertFalse(created["admitted"])
        self.assert_refusal(
            world.facade,
            "plan_create",
            {
                "instrument_id": _SCENE,
                "evidence_ids": [gnss_id, raster_id],
                "parameters": {"bind": "retained"},
            },
            BINDING_REJECTED,
        )
        narrow = self.world(
            "model.narrow",
            grants=["plan.create", "evidence.read"],
            instruments=["geo.band_index@1.0.0"],
            store=world.store,
            root=world.root,
        )
        self.assert_refusal(
            narrow.facade,
            "plan_create",
            {
                "instrument_id": _SCENE,
                "evidence_ids": [raster_id, gnss_id],
                "parameters": {"bind": "retained"},
            },
            MISSING_GRANT,
        )
