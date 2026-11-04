# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from pathlib import Path

from odsp.adapters.covariance_records import validate_snapshot
from odsp.calibration_inspection import inspect_certificate
from odsp.calibrated_window import declare_window
from odsp.covariance_workflow import execute_covariance, validate_source_link
from odsp.geometry_covariance_contract import validate_request
from odsp.instruments.drift import estimate
from odsp.laboratory_profiles import normalize as lab_normalize
from odsp.linear_response import make_request, preview
from odsp.metrology_clearance import inspection
from odsp.physical_measurement_profiles import normalize
from odsp.residual_view import project
from odsp.scientific_state import project_state
from tests.support import OdspTest

_DCC = b"""<?xml version="1.0" encoding="UTF-8"?>
<dcc:digitalCalibrationCertificate schemaVersion="3.3.0" xmlns:dcc="https://ptb.de/dcc" xmlns:si="https://ptb.de/si">
  <dcc:administrativeData>
    <dcc:coreData><dcc:uniqueIdentifier>cert-1</dcc:uniqueIdentifier></dcc:coreData>
    <dcc:items><dcc:item id="item-1"><dcc:identifications><dcc:identification>
      <dcc:issuer>manufacturer</dcc:issuer><dcc:value>gauge-1</dcc:value>
    </dcc:identification></dcc:identifications></dcc:item></dcc:items>
  </dcc:administrativeData>
  <dcc:measurementResults>
    <dcc:quantity id="q1"><si:real><si:value>1.0</si:value><si:unit>m</si:unit></si:real></dcc:quantity>
  </dcc:measurementResults>
</dcc:digitalCalibrationCertificate>
"""


class W4PortTest(OdspTest):
    def test_geometry_response_temperature_and_drift(self) -> None:
        checked = validate_request(
            {
                "schema": "covariance-geometry-request-v1",
                "experiment_id": "exp-1",
                "metric": "affine_invariant",
                "coordinates": [{"name": "x", "unit": "m"}, {"name": "y", "unit": "m"}],
                "frame": "sensor",
                "covariance_a": [[1.0, 0.0], [0.0, 1.0]],
                "covariance_b": [[2.0, 0.0], [0.0, 2.0]],
                "parameters": [0.0, 0.5, 1.0],
                "settings": {
                    "symmetry_tolerance": 1e-12,
                    "eigenvalue_floor": 1e-8,
                    "condition_limit": 1e4,
                    "relative_tolerance": 1e-10,
                    "absolute_tolerance": 1e-10,
                },
            }
        )
        self.assertEqual(checked["metric"], "affine_invariant")
        record = preview(make_request("scalar-square.v1", [2.0], [0.01]))
        self.assertEqual(record["authority"]["state_admission"], "not_performed")
        self.assertAlmostEqual(record["calculation"]["predicted_output"][0], 4.04, delta=1e-12)
        self.assertEqual(normalize("temperature.contact.v1", "degC", 26.85, 0.1), (300.0, 0.1))
        self.assertEqual(lab_normalize("chemistry.amount_concentration.v1", "mol/L", 1.0, 0.01), (1000.0, 10.0))
        self.assertEqual(estimate([{"t": 0, "v": 1}, {"t": 2, "v": 5}])["slope_per_second"], 2.0)

    def test_dcc_clearance_and_blocked_provider_execution(self) -> None:
        report = inspect_certificate(_DCC)
        self.assertEqual(report["schema_inspection"]["status"], "INSPECTION_PROFILE_PASSED")
        self.assertEqual(report["correction_authorization"]["status"], "NOT_GRANTED")
        raw = (Path(__file__).resolve().parents[1] / "tests/fixtures/pilot/metrology/inspection.json").read_bytes()
        self.assertEqual(inspection(raw)["profile"], "bim-clearance.v1")
        propagated = execute_covariance({"jacobian": [[2.0]], "covariance": [[0.25]]})
        self.assertEqual(propagated["matrix"], [[1.0]])
        self.assertEqual(propagated["repository"], "orphicsystems/Notations-Sensitivity-Testbed")
        self.assertNotIn("Repository not found", str(propagated))
        window = declare_window(
            {
                "window_id": "w-1",
                "start": "2026-01-01T00:00:00Z",
                "end": "2026-01-01T01:00:00Z",
                "observable": {
                    "observable_id": "temp-1",
                    "unit": "K",
                    "clock": "2026-01-01T00:00:00Z",
                    "calibration_ref": "sha256:" + ("ab" * 32),
                    "uncertainty": "declared",
                },
            }
        )
        self.assertFalse(window["authorizes_execution"])
        view = project(
            {
                "policy": {"cusum": {"threshold": 1.0, "drift": 0.1}},
                "rows": [{"t": 0.0, "residual": 0.2, "unit": "K"}],
            }
        )
        self.assertIsNone(view["cusum"]["probability"])
        self.assertIsNone(view["joint_covariance"])
        state = project_state({"data": {"covariance": [[1.0]]}}, stage="output_covariance", entity_id="gauge-1")
        self.assertFalse(state["mean_invented"])
        snapshot = validate_snapshot({"schema": "odsp.covariance_record.v1", "matrix": [[1.0, 0.0], [0.0, 1.0]]})
        self.assertFalse(snapshot["admitted_as_evidence"])
        artifact = {"schema": "ciw.covariance.v1", "matrix": [[1.0]]}
        validate_source_link(
            {
                "source_result_id": "r1",
                "source_artifact": "output_covariance",
                "source_covariance": artifact,
                "jacobian": [[1.0]],
                "output_quantity_ids": ["q"],
                "output_units": ["m"],
                "output_frame": "sensor",
                "output_reference_values": [0.0],
                "map_kind": "identity",
            },
            {"r1": {"operation_id": "jspt.covariance-propagate.v1", "data": {"output_covariance": artifact}}},
        )
