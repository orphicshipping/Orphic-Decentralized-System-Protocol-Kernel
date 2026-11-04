# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

from odsp.canonical import digest_of
from odsp.instruments.covariance import validate_capture
from odsp.pilot_records import validate_run_structure
from odsp.process_policy import ProcessPolicy, ProcessPolicyHeld
from odsp.registry import default_registry
from odsp.runner import check_seal, execute
from odsp.service_admit import admit_arguments
from tests.support import CAPTURE, OdspTest


def _run() -> dict:
    return {
        "run_schema": "run.v1",
        "run_id": "run-1",
        "evidence_id": "sha256:" + ("ab" * 32),
        "instrument": "gauge-1",
        "metadata": {
            "duration_s": 2.0,
            "sample_count": 2,
            "coordinate_frame": "sensor",
            "provenance": {"source": "operator"},
        },
        "time_s": [0.0, 1.0],
        "channels": {"x": {"unit": "m", "values": [1.0, None]}},
    }


class W1PortTest(OdspTest):
    def test_default_registry_is_declarative_and_drops_pilot_side_workflows(self) -> None:
        registry = default_registry()
        names = {item["operation_id"] for item in registry.describe()}
        self.assertIn("physical.covariance_propagate@1.0.1", names)
        self.assertNotIn("particles.hoomd-md.v1", names)
        self.assertNotIn("data.assess-polymer-cycle.v1", names)
        capture = validate_capture(CAPTURE)
        job = {
            "instrument_id": "physical.covariance_propagate@1.0.1",
            "parameters": {"model": "identity"},
            "capture": capture,
            "input_digest": digest_of(capture),
        }
        sealed = execute(registry, _run(), "physical.covariance_propagate@1.0.1", {"job": job})
        check_seal(sealed)
        self.assertEqual(sealed["status"], "ok")
        self.assertEqual(sealed["result"]["executed_by"], "physical.covariance_propagate@1.0.1")
        self.assertEqual(sealed["result"]["execution"], "in_process")
        self.assertEqual(sealed["runtime"]["execution"], "in_process")
        self.assertNotIn("sandbox", sealed["runtime"])
        self.assertEqual(sealed["result"]["stations"][0]["mean_m"], capture["stations"][0]["mean_m"])
        refused = execute(registry, _run(), "missing.operation.v1", {})
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(
            refused["refusal"],
            {
                "status": "refused",
                "code": "operation_unavailable",
                "message": "operation_unavailable",
                "authorizes_execution": False,
            },
        )

    def test_declared_band_result_is_not_accepted_on_needs_review_alone(self) -> None:
        from odsp.instrument_contracts import accept_result
        from odsp.refusals import Refusal

        body = {
            "instrument_id": "geo.band_index@1.0.0",
            "evidence_ids": ["sha256:" + ("ab" * 32)],
            "parameters": {"index": "ndvi"},
        }
        with self.assertRaises(Refusal):
            accept_result(
                {"instrument_id": body["instrument_id"], "needs_review": True},
                body=body,
                captures=[],
            )

    def test_bubblewrap_is_optional_and_pivot_root_stays_the_default(self) -> None:
        limits = ProcessPolicy()
        self.assertEqual(limits.resolve()["sandbox"], "pivot_root")
        self.assertEqual(limits.resolve()["bubblewrap"], "not_selected")
        preview = ProcessPolicy(mode="bubblewrap").bubblewrap_argv(["/bin/true"], "/var/tmp/odsp-work")
        self.assertEqual(preview[0], "bwrap")
        self.assertIn("--unshare-all", preview)
        self.assertEqual(preview[-2], "--")
        try:
            resolved = ProcessPolicy(mode="bubblewrap").resolve()
        except ProcessPolicyHeld as exc:
            self.assertEqual(exc.reason, "bubblewrap_missing")
        else:
            self.assertEqual(resolved["sandbox"], "pivot_root")
            self.assertEqual(resolved["executes_sandbox"], "pivot_root")

    def test_admit_walks_nested_pin_fields_and_the_byte_budget(self) -> None:
        admit_arguments("capabilities_list", {})
        with self.assertRaises(Exception) as caught:
            admit_arguments("plan_create", {"parameters": {"checkout": "pilot"}})
        self.assertEqual(getattr(caught.exception, "code", None), "model_supplied_path")
        huge = {"note": "x" * 70000}
        with self.assertRaises(Exception) as budget:
            admit_arguments("review_request", huge)
        self.assertEqual(getattr(budget.exception, "code", None), "invalid_argument")

    def test_dispatched_instrument_crash_is_outcome_unknown(self) -> None:
        from odsp.isolation import InstrumentCrashed
        import odsp.facade as facade_module

        world = self.world()
        evidence_id = world.store.retain_observation(
            {
                "schema": "odsp.geographic_capture.v1",
                "capture_type": "geo.metrology",
                "source_identity": "survey-rig-7",
                "crs": "EPSG:32618",
                "epoch": "2026-10-01T00:00:00Z",
                "stations": [
                    {
                        "station_id": "A",
                        "mean_m": [1.0, 2.0, 3.0],
                        "covariance_m2": [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                    }
                ],
            },
            operator_id="operator.local",
        )["digest"]
        created = world.facade.call(
            "plan_create",
            {
                "instrument_id": "physical.covariance_propagate@1.0.1",
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity"},
            },
        )
        operator = self.operator_for(world)
        operator.facade.admit_plan(created["plan_id"], created["digest"])

        def _crash(*_args: object, **_kwargs: object) -> dict:
            raise InstrumentCrashed("invalid_job")

        original = facade_module.run_instrument
        facade_module.run_instrument = _crash  # type: ignore[assignment]
        try:
            self.assert_refusal(
                world.facade,
                "run_submit",
                {"plan_id": created["plan_id"], "attempt_key": "unknown-outcome"},
                "outcome_unknown",
            )
        finally:
            facade_module.run_instrument = original

        def _boom(*_args: object, **_kwargs: object) -> dict:
            raise RuntimeError("worker disappeared after dispatch")

        created = world.facade.call(
            "plan_create",
            {
                "instrument_id": "physical.covariance_propagate@1.0.1",
                "evidence_ids": [evidence_id],
                "parameters": {"model": "identity"},
            },
        )
        operator.facade.admit_plan(created["plan_id"], created["digest"])
        facade_module.run_instrument = _boom  # type: ignore[assignment]
        try:
            self.assert_refusal(
                world.facade,
                "run_submit",
                {"plan_id": created["plan_id"], "attempt_key": "unknown-generic"},
                "outcome_unknown",
            )
        finally:
            facade_module.run_instrument = original
        validate_run_structure(_run())
