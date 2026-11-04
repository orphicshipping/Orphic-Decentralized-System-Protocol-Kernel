# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import math
import os
import sys
from pathlib import Path

from odsp.instruments.control_reconcile import CHI_SQUARE_95_DF2, INSTRUMENT_ID as RECONCILE_ID, critical_value
from odsp.instruments.crs_reproject import INSTRUMENT_ID as REPROJECT_ID
from odsp.refusals import BINDING_REJECTED, PERSON_SUBJECT_FORBIDDEN
from tests.support import INSTRUMENT, OdspTest

# PROJ documentation, Web Mercator, worked example:
# `echo 2 49 | proj +proj=webmerc +datum=WGS84` prints 222638.98 6274861.39.
# https://proj.org/en/stable/operations/projections/webmerc.html
_PUBLISHED_EASTING_M = 222638.98
_PUBLISHED_NORTHING_M = 6274861.39
# NIST/SEMATECH e-Handbook 1.3.6.7.4, nu=2, P(chi-square < critical) = 0.95.
_NIST_CRITICAL = 5.991
_GEO_INSTRUMENTS = [INSTRUMENT, REPROJECT_ID, RECONCILE_ID]
_PREFIX = Path(os.environ.get("ODSP_PYPROJ_PREFIX", str(Path.home() / ".odsp-pin")))


def _matrix(east: float, north: float, up: float) -> list[list[float]]:
    return [[east, 0.0, 0.0], [0.0, north, 0.0], [0.0, 0.0, up]]


def _gnss(*, crs: str, coordinates: list[float], fix: str = "fixed", variance: float = 0.25) -> dict:
    return {
        "schema": "odsp.gnss_rtk_capture.v1",
        "capture_type": "geo.gnss_rtk",
        "source_identity": "base-7",
        "subject_class": "infrastructure",
        "crs": crs,
        "epoch": "2026-10-01T00:00:00Z",
        "points": [
            {
                "point_id": "P1",
                "fix": fix,
                "coordinates": coordinates,
                "covariance_enu_m2": _matrix(variance, variance, variance),
            }
        ],
    }


class GeoCoreTest(OdspTest):
    def test_published_webmercator_and_secant_scale(self) -> None:
        self.assertEqual(CHI_SQUARE_95_DF2, critical_value(0.05, 2))
        self.assertAlmostEqual(round(CHI_SQUARE_95_DF2, 3), _NIST_CRITICAL, places=3)
        if not (_PREFIX / "pyproj").is_dir():
            self.fail("pinned pyproj is not installed under " + str(_PREFIX))
        previous_prefix = os.environ.get("ODSP_PYPROJ_PREFIX")
        os.environ["ODSP_PYPROJ_PREFIX"] = str(_PREFIX)
        model = self.world(instruments=_GEO_INSTRUMENTS)
        operator = self.world(
            "operator.admit",
            grants=["plan.admit"],
            instruments=_GEO_INSTRUMENTS,
            store=model.store,
            root=model.root,
        )
        evidence_id = model.store.retain_observation(
            _gnss(crs="EPSG:4326", coordinates=[2.0, 49.0, 100.0], variance=0.25),
            operator_id="operator.local",
        )["digest"]
        inspected = model.facade.call("capture_inspect", {"evidence_id": evidence_id})
        self.assertEqual(inspected["capture_type"], "geo.gnss_rtk")
        self.assertEqual(inspected["point_count"], 1)
        created = model.facade.call(
            "plan_create",
            {
                "instrument_id": REPROJECT_ID,
                "evidence_ids": [evidence_id],
                "parameters": {"target_crs": "EPSG:3857"},
            },
        )
        operator.facade.admit_plan(created["plan_id"], created["digest"])
        sys.path.insert(0, str(_PREFIX))
        try:
            import pyproj

            original = pyproj.Transformer.from_crs

            def _host_must_not_run(*_args: object, **_kwargs: object) -> None:
                raise AssertionError("the facade called pyproj in-process")

            pyproj.Transformer.from_crs = _host_must_not_run  # type: ignore[method-assign]
            try:
                run = model.facade.call(
                    "run_submit",
                    {"plan_id": created["plan_id"], "attempt_key": "reproject-published"},
                )
            finally:
                pyproj.Transformer.from_crs = original  # type: ignore[method-assign]
        finally:
            sys.path.remove(str(_PREFIX))
            if previous_prefix is None:
                os.environ.pop("ODSP_PYPROJ_PREFIX", None)
            else:
                os.environ["ODSP_PYPROJ_PREFIX"] = previous_prefix
        self.assertEqual(run["status"], "succeeded")
        payload = model.facade.call("evidence_get", {"evidence_id": run["result_id"]})["payload"]
        point = payload["points"][0]
        self.assertAlmostEqual(point["easting_m"], _PUBLISHED_EASTING_M, delta=0.01)
        self.assertAlmostEqual(point["northing_m"], _PUBLISHED_NORTHING_M, delta=0.01)
        self.assertEqual(point["height_m"], 100.0)
        scale = 1.0 / math.cos(math.radians(49.0))
        self.assertAlmostEqual(point["covariance_enu_m2"][0][0], (scale * scale) * 0.25, places=9)
        self.assertEqual(payload["proj_network"], "OFF")

    def test_reconcile_chi_square_needs_review(self) -> None:
        model = self.world(instruments=_GEO_INSTRUMENTS)
        operator = self.world(
            "operator.admit",
            grants=["plan.admit"],
            instruments=_GEO_INSTRUMENTS,
            store=model.store,
            root=model.root,
        )
        # Both variances are 0.125, so C = 0.25. Residuals 0.5 and 0.25 then give
        # 0.5**2/0.25 + 0.25**2/0.25 = 1.25, below the NIST critical value 5.991.
        control_id = model.store.retain_observation(
            _gnss(
                crs="EPSG:3857",
                coordinates=[_PUBLISHED_EASTING_M, _PUBLISHED_NORTHING_M, 100.0],
                fix="control",
                variance=0.125,
            ),
            operator_id="operator.local",
        )["digest"]
        survey_id = model.store.retain_observation(
            _gnss(
                crs="EPSG:3857",
                coordinates=[_PUBLISHED_EASTING_M + 0.5, _PUBLISHED_NORTHING_M + 0.25, 100.0],
                variance=0.125,
            ),
            operator_id="operator.local",
        )["digest"]
        created = model.facade.call(
            "plan_create",
            {
                "instrument_id": RECONCILE_ID,
                "evidence_ids": [survey_id, control_id],
                "parameters": {"confidence": "0.95"},
            },
        )
        operator.facade.admit_plan(created["plan_id"], created["digest"])
        run = model.facade.call(
            "run_submit",
            {"plan_id": created["plan_id"], "attempt_key": "reconcile-published"},
        )
        payload = model.facade.call("evidence_get", {"evidence_id": run["result_id"]})["payload"]
        self.assertTrue(payload["needs_review"])
        self.assertEqual(payload["critical_value"], CHI_SQUARE_95_DF2)
        self.assertEqual(payload["reconciliation"]["status"], "held")
        self.assertIsNone(payload["reconciliation"]["reconciled_points_m"])
        point = payload["points"][0]
        self.assertAlmostEqual(point["chi_square"], 1.25, places=9)
        self.assertTrue(point["consistent"])
        self.assertEqual(point["residual_m"], [0.5, 0.25, 0.0])
        review = model.facade.call(
            "review_request",
            {"subject_id": run["result_id"], "note": "held projection"},
        )
        self.assertEqual(review["status"], "pending")
        self.assertFalse(review["model_writable"])

    def test_person_subject_and_cross_type_binding_are_refused(self) -> None:
        model = self.world(instruments=_GEO_INSTRUMENTS)
        person = _gnss(crs="EPSG:4326", coordinates=[2.0, 49.0, 0.0])
        person["subject_class"] = "person"
        with self.assertRaises(Exception) as caught:
            model.store.retain_observation(person, operator_id="operator.local")
        self.assertEqual(getattr(caught.exception, "code", None), PERSON_SUBJECT_FORBIDDEN)
        named = _gnss(crs="EPSG:4326", coordinates=[2.0, 49.0, 0.0])
        named["person_name"] = "someone"
        with self.assertRaises(Exception) as named_caught:
            model.store.retain_observation(named, operator_id="operator.local")
        self.assertEqual(getattr(named_caught.exception, "code", None), PERSON_SUBJECT_FORBIDDEN)
        gnss_id = model.store.retain_observation(
            _gnss(crs="EPSG:4326", coordinates=[2.0, 49.0, 0.0]),
            operator_id="operator.local",
        )["digest"]
        from tests.support import CAPTURE

        metrology_id = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        self.assert_refusal(
            model.facade,
            "plan_create",
            {
                "instrument_id": REPROJECT_ID,
                "evidence_ids": [metrology_id],
                "parameters": {"target_crs": "EPSG:3857"},
            },
            BINDING_REJECTED,
        )
        self.assert_refusal(
            model.facade,
            "plan_create",
            {
                "instrument_id": INSTRUMENT,
                "evidence_ids": [gnss_id],
                "parameters": {"model": "identity"},
            },
            BINDING_REJECTED,
        )
        self.assert_refusal(
            model.facade,
            "plan_create",
            {
                "instrument_id": RECONCILE_ID,
                "evidence_ids": [gnss_id, metrology_id],
                "parameters": {"confidence": "0.95"},
            },
            BINDING_REJECTED,
        )
        self.assert_refusal(
            model.facade,
            "plan_create",
            {
                "instrument_id": REPROJECT_ID,
                "evidence_ids": [gnss_id],
                "parameters": {"target_crs": "EPSG:3857", "person_name": "someone"},
            },
            PERSON_SUBJECT_FORBIDDEN,
        )
