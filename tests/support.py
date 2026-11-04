# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from odsp.facade import Facade
from odsp.policy import load_policy
from odsp.store import Store
from odsp.surface import MODEL_GRANTS

REPO = Path(__file__).resolve().parents[1]
INSTRUMENT = "physical.covariance_propagate@1.0.1"

CAPTURE = {
    "schema": "odsp.geographic_capture.v1",
    "capture_type": "geo.metrology",
    "source_identity": "survey-rig-7",
    "crs": "EPSG:32618",
    "epoch": "2026-10-01T00:00:00Z",
    "stations": [
        {
            "station_id": "A",
            "mean_m": [8.0, 4.0, 2.0],
            "covariance_m2": [
                [0.5, 0.0, 0.0],
                [0.0, 0.25, 0.0],
                [0.0, 0.0, 0.125],
            ],
        }
    ],
}


def write_policy(directory: Path, principal: str, grants: list[str], *, instruments: list[str] | None = None) -> Path:
    body = {
        "schema": "odsp.launch_policy.v1",
        "principal_id": principal,
        "operator_id": "operator.local",
        "grants": grants,
        "instruments": [INSTRUMENT] if instruments is None else instruments,
        "compare": {"summary": "covariance_trace"},
    }
    path = directory / f"{principal}.json"
    path.write_text(json.dumps(body), encoding="utf-8")
    return path


class World:
    def __init__(self, principal: str, grants: list[str], *, instruments: list[str] | None = None, store: Store | None = None, root: Path | None = None) -> None:
        self.root = root or Path(tempfile.mkdtemp(prefix="odsp-test-"))
        self.policy_path = write_policy(self.root, principal, grants, instruments=instruments)
        self._owns_store = store is None
        if store is None:
            self.store = Store(self.root / "evidence")
        else:
            self.store = store
        self.facade = Facade(load_policy(self.policy_path), self.store)

    def close(self) -> None:
        if not self._owns_store:
            return
        self.store.close()
        shutil.rmtree(self.root, ignore_errors=True)


class OdspTest(unittest.TestCase):
    def setUp(self) -> None:
        self._worlds: list[World] = []

    def tearDown(self) -> None:
        for world in self._worlds:
            world.close()

    def world(self, principal: str = "model.survey", grants: list[str] | None = None, **kwargs: object) -> World:
        chosen = list(MODEL_GRANTS) if grants is None else grants
        world = World(principal, chosen, **kwargs)  # type: ignore[arg-type]
        self._worlds.append(world)
        return world

    def operator_for(self, model: World) -> World:
        """A different principal that may admit the model's plans."""
        return self.world(
            "operator.admit",
            grants=["plan.admit", "operator.review_resolve"],
            store=model.store,
            root=model.root,
        )

    def assert_refusal(self, facade: Facade, tool: str, arguments: dict, code: str) -> None:
        with self.assertRaises(Exception) as caught:
            facade.call(tool, arguments)
        self.assertEqual(getattr(caught.exception, "code", None), code)
        self.assertTrue(getattr(caught.exception, "final", False))
