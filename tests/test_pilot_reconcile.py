# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

from odsp.canonical import canonical_bytes
from odsp.instruments.control_reconcile import chi_square_survival, critical_value
from odsp.reference_check import jacobian_check
from odsp.wgs84_enu import WGS84_A_M, WGS84_F, coordinates_enu, local_frame_pipeline
from tests.support import CAPTURE, INSTRUMENT, OdspTest

_PILOT = "34361b982537e1d9b9cbf7aad5ed9b99cff3887f"
_PREFIX = Path(os.environ.get("ODSP_PYPROJ_PREFIX", str(Path.home() / ".odsp-pin")))


def _position(lon: float = 0, lat: float = 0, height: float = 0) -> dict[str, float]:
    return {"longitude_deg": lon, "latitude_deg": lat, "ellipsoid_height_m": height}


class PilotReferenceTest(OdspTest):
    def test_pilot_enu_vectors_and_proj_pipeline(self) -> None:
        """tests/test_geomatics_gis.py:21-42 at the recorded pilot SHA."""
        result = coordinates_enu(
            _position(),
            [_position(), _position(height=100), _position(lon=90), _position(lat=90)],
        )
        semi_minor = WGS84_A_M * (1 - WGS84_F)
        self.assertAlmostEqual(result["origin_ecef_m"][0], WGS84_A_M, delta=1e-8)
        for point, expected in zip(
            result["points"],
            [[0, 0, 0], [0, 0, 100], [WGS84_A_M, 0, -WGS84_A_M], [0, semi_minor, -WGS84_A_M]],
        ):
            for got, want in zip(point["enu_m"], expected):
                self.assertAlmostEqual(got, want, delta=1e-8)
        for got, want in zip(result["points"][-1]["ecef_m"], [0, 0, semi_minor]):
            self.assertAlmostEqual(got, want, delta=1e-8)
        oblique = coordinates_enu(
            _position(lon=-79.5, lat=43.77, height=160),
            [_position(lon=-79.5, lat=43.77, height=180), _position(lon=-79.49, lat=43.78)],
        )
        for got, want in zip(oblique["points"][0]["enu_m"], [0, 0, 20]):
            self.assertAlmostEqual(got, want, delta=1e-8)
        distant = oblique["points"][1]
        ecef_delta = [distant["ecef_m"][i] - oblique["origin_ecef_m"][i] for i in range(3)]
        self.assertAlmostEqual(
            math.sqrt(sum(item * item for item in ecef_delta)),
            math.sqrt(sum(item * item for item in distant["enu_m"])),
            delta=1e-6,
        )
        for bad in (_position(lon=181), _position(lat=-91), _position(height=1e8), _position(height=float("nan"))):
            with self.assertRaises(ValueError):
                coordinates_enu(_position(), [bad])
        if not (_PREFIX / "pyproj").is_dir():
            self.fail("pyproj 3.7.2 prefix is not installed at " + str(_PREFIX))
        sys.path.insert(0, str(_PREFIX))
        try:
            from pyproj import Transformer

            pipeline = local_frame_pipeline((0.0, 0.0, 0.0))
            self.assertIn("+proj=topocentric", pipeline)
            self.assertIn("+ellps=WGS84", pipeline)
            transformed = Transformer.from_pipeline(pipeline).transform(90, 0, 0)
            analytic = result["points"][2]["enu_m"]
            for got, want in zip(transformed, analytic):
                self.assertAlmostEqual(got, want, delta=1e-6)
        finally:
            sys.path.remove(str(_PREFIX))
        self.assertEqual(_PILOT, "34361b982537e1d9b9cbf7aad5ed9b99cff3887f")
        self.assertEqual(_PREFIX, Path(os.environ.get("ODSP_PYPROJ_PREFIX", str(Path.home() / ".odsp-pin"))))

    def test_pilot_chi_square_vectors(self) -> None:
        """tests/test_fluid_experiment.py:238-241 at the recorded pilot SHA."""
        cases = (
            (1, 3.841458820694124),
            (2, 5.991464547107979),
            (3, 7.814727903251179),
            (4, 9.487729036781154),
            (10, 18.307038053275146),
        )
        for df, critical in cases:
            self.assertAlmostEqual(chi_square_survival(critical, df), 0.05, delta=2e-14)
            self.assertAlmostEqual(critical_value(0.05, df), critical, delta=2e-12)

    def test_webmerc_covariance_matches_the_rational_check(self) -> None:
        """Pilot reference_check on the Web Mercator scale Jacobian. Not an ENU propagation."""
        latitude = 49.0
        scale = 1.0 / math.cos(math.radians(latitude))
        covariance = [[0.25, 0.0, 0.0], [0.0, 0.25, 0.0], [0.0, 0.0, 0.25]]
        jacobian = [scale, 0.0, 0.0, 0.0, scale, 0.0, 0.0, 0.0, 1.0]
        propagated = [
            [scale * scale * 0.25, 0.0, 0.0],
            [0.0, scale * scale * 0.25, 0.0],
            [0.0, 0.0, 0.25],
        ]
        record = jacobian_check(jacobian, covariance, propagated)
        self.assertEqual(record["outcome"], "passed")
        with self.assertRaises(ValueError):
            jacobian_check(jacobian, covariance, [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]])

    def test_nan_nested_authority_and_store_defects_stay_closed(self) -> None:
        with self.assertRaises(ValueError):
            canonical_bytes({"height_m": float("nan")})
        world = self.world(grants=["plan.create", "evidence.read"])
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        self.assert_refusal(
            world.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity", "pin": {"repository": "pilot"}},
            },
            "untrusted_identity_field",
        )
        self.assert_refusal(
            world.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity", "agent_id": "spoofed"},
            },
            "untrusted_identity_field",
        )
        source = (Path(__file__).resolve().parents[1] / "src" / "odsp" / "store.py").read_text(encoding="utf-8")
        self.assertNotIn("ncp-retained", source)
        self.assertNotIn("TMPDIR", source)
        self.assertNotIn('getattr(os, "O_NOFOLLOW"', source)
        self.assertFalse(hasattr(world.store, "release"))
        self.assertIsNone(os.environ.get("ODSP_EVIDENCE_ROOT"))

    def test_refusal_schema_accepts_an_optional_artifact_id(self) -> None:
        import jsonschema

        schema = {
            "type": "object",
            "additionalProperties": False,
            "required": ["final", "code", "message"],
            "properties": {
                "final": {"type": "boolean"},
                "code": {"type": "string"},
                "message": {"type": "string"},
                "artifact_id": {"type": "string"},
            },
        }
        payload = {"final": True, "code": "missing_grant", "message": "refused"}
        jsonschema.validate(payload, schema)
        jsonschema.validate({**payload, "artifact_id": "sha256:" + ("ab" * 32)}, schema)
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate({**payload, "unexpected": 1}, schema)
