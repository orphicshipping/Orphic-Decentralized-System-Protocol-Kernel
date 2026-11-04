# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from odsp.instruments import covariance as covariance_module
from odsp.instruments.covariance import validate_capture
from odsp.isolation import assert_isolated
from odsp.refusals import ISOLATION_UNAVAILABLE, NOT_A_CAPTURE, NOT_FOUND, Refusal
from odsp.surface import MODEL_GRANTS
from odsp.transport_stub import serve_private_stream
from tests.support import CAPTURE, INSTRUMENT, REPO, OdspTest


def _independent_scale(capture: dict, factor: float) -> list[dict]:
    """Test-side propagation. This is not the instrument module."""
    stations = []
    for station in capture["stations"]:
        stations.append(
            {
                "station_id": station["station_id"],
                "mean_m": [factor * value for value in station["mean_m"]],
                "covariance_m2": [
                    [factor * factor * station["covariance_m2"][i][j] for j in range(3)]
                    for i in range(3)
                ],
            }
        )
    return stations


class EndToEndTest(OdspTest):
    def test_inspect_plan_admit_run_retain_compare_review(self) -> None:
        model = self.world()
        operator = self.operator_for(model)
        evidence_id = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        inspected = model.facade.call("capture_inspect", {"evidence_id": evidence_id})
        self.assertEqual(inspected["ok"], True)
        self.assertEqual(inspected["crs"], "EPSG:32618")
        self.assertEqual(inspected["epoch"], "2026-10-01T00:00:00Z")
        self.assertEqual(inspected["source_identity"], "survey-rig-7")
        self.assertEqual(inspected["station_count"], 1)
        self.assertNotIn("path", json.dumps(inspected))

        calls = {"n": 0}
        original_propagate = covariance_module.propagate

        def _refuse_inprocess(*_args: object, **_kwargs: object) -> None:
            calls["n"] += 1
            raise AssertionError("facade called the instrument in-process")

        covariance_module.propagate = _refuse_inprocess  # type: ignore[method-assign]
        try:
            results = {}
            for model_name, factor in (("identity", 1.0), ("scale_half", 0.5)):
                created = model.facade.call(
                    "plan_create",
                    {
                        "instrument_id": INSTRUMENT,
                        "evidence_ids": [evidence_id],
                        "parameters": {"model": model_name},
                    },
                )
                self.assertFalse(created["admitted"])
                admitted = operator.facade.admit_plan(created["plan_id"], created["digest"])
                self.assertEqual(admitted["status"], "admitted")
                run = model.facade.call(
                    "run_submit",
                    {"plan_id": created["plan_id"], "attempt_key": f"attempt-{model_name}"},
                )
                self.assertEqual(run["status"], "succeeded")
                self.assertFalse(run["admitted_as_evidence"])
                replay = model.facade.call(
                    "run_get",
                    {"attempt_key": f"attempt-{model_name}"},
                )
                self.assertEqual(replay["result_id"], run["result_id"])
                self.assertTrue(replay["replay"])
                again = model.facade.call(
                    "run_submit",
                    {"plan_id": created["plan_id"], "attempt_key": f"attempt-{model_name}"},
                )
                self.assertTrue(again["replay"])
                self.assertEqual(again["result_id"], run["result_id"])
                payload = model.facade.call("evidence_get", {"evidence_id": run["result_id"]})
                self.assertEqual(payload["kind"], "result")
                expected = _independent_scale(validate_capture(CAPTURE), factor)
                self.assertEqual(payload["payload"]["stations"], expected)
                self.assert_refusal(
                    model.facade,
                    "capture_inspect",
                    {"evidence_id": run["result_id"]},
                    NOT_A_CAPTURE,
                )
                results[model_name] = run["result_id"]
        finally:
            covariance_module.propagate = original_propagate
        self.assertEqual(calls["n"], 0)

        compared = model.facade.call(
            "compare",
            {"left_id": results["identity"], "right_id": results["scale_half"]},
        )
        self.assertEqual(compared["summary"], "covariance_trace")
        self.assertEqual(compared["left"]["traces"]["A"], 0.875)
        self.assertEqual(compared["right"]["traces"]["A"], 0.21875)
        self.assertEqual(compared["delta"]["A"], 0.21875 - 0.875)

        stranger = self.world("model.other", store=model.store, root=model.root)
        self.assert_refusal(
            stranger.facade,
            "evidence_get",
            {"evidence_id": results["identity"]},
            NOT_FOUND,
        )
        visible = stranger.facade.call("evidence_list", {"kind": "observation"})
        self.assertEqual(visible["artifacts"][0]["digest"], evidence_id)

        projection = model.facade.call("observe", {"evidence_id": evidence_id})
        self.assertTrue(projection["projection"]["held"])
        self.assertFalse(projection["projection"]["admitted_as_evidence"])

        review = model.facade.call(
            "review_request",
            {"subject_id": results["scale_half"], "note": "check station A"},
        )
        self.assertEqual(review["status"], "pending")
        self.assertFalse(review["model_writable"])
        status = model.facade.call("review_status", {"review_id": review["review_id"]})
        self.assertEqual(status["status"], "pending")
        resolved = operator.facade.resolve_review(review["review_id"], "accepted", "operator checked the trace")
        self.assertEqual(resolved["status"], "accepted")
        status = model.facade.call("review_status", {"review_id": review["review_id"]})
        self.assertEqual(status["status"], "accepted")

        kinds = {event["kind"] for event in model.store.audit_events()}
        self.assertTrue({"admission", "run", "review"} <= kinds)
        run_events = [event for event in model.store.audit_events() if event["kind"] == "run" and event["code"] == "retain"]
        self.assertEqual(len(run_events), 2)

    def test_user_namespace_denial_is_an_explicit_block(self) -> None:
        from odsp import isolation

        original = isolation.subprocess.run

        def _denied(*_args: object, **_kwargs: object) -> object:
            class _Result:
                returncode = 1
                stderr = b"unshare: Operation not permitted"
                stdout = b""

            return _Result()

        isolation.subprocess.run = _denied  # type: ignore[assignment]
        try:
            reason = isolation.user_namespace_block()
        finally:
            isolation.subprocess.run = original  # type: ignore[assignment]
        self.assertIsNotNone(reason)
        self.assertIn("BLOCKED", reason or "")

    def test_isolation_probe_hides_host_and_blocks_network(self) -> None:
        from odsp.isolation import user_namespace_block

        blocked = user_namespace_block()
        if blocked:
            self.skipTest(blocked)
        canary = Path("/tmp/odsp-e2e-canary")
        canary.write_text("secret\n", encoding="utf-8")
        try:
            report = assert_isolated([str(canary), "/agent", "/home/ubuntu"])
        finally:
            canary.unlink(missing_ok=True)
        self.assertEqual(report["visible"], [])
        self.assertEqual(report["net_interfaces"], ["lo"])
        self.assertFalse(report["usr_writable"])
        self.assertEqual(report["cap_eff"], "0000000000000000")
        self.assertEqual(report["cap_bnd"], "0000000000000000")
        self.assertEqual(report["no_new_privs"], "1")
        self.assertNotIn("ODSP_CANARY", report["env"])

    def test_isolation_refusal_retains_nothing(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = world.facade.call(
            "plan_create",
            {"instrument_id": INSTRUMENT, "evidence_ids": [evidence_id], "parameters": {"model": "identity"}},
        )
        self.operator_for(world).facade.admit_plan(created["plan_id"], created["digest"])

        def _down(*_args: object, **_kwargs: object) -> dict:
            raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.")

        import odsp.facade as facade_module

        original_runner = facade_module.run_instrument
        facade_module.run_instrument = _down  # type: ignore[assignment]
        try:
            self.assert_refusal(
                world.facade,
                "run_submit",
                {"plan_id": created["plan_id"], "attempt_key": "blocked-attempt"},
                ISOLATION_UNAVAILABLE,
            )
        finally:
            facade_module.run_instrument = original_runner
        self.assertIsNone(world.store.get_run("blocked-attempt"))
        listed = world.facade.call("evidence_list", {"kind": "result"})
        self.assertEqual(listed["artifacts"], [])

    def test_stream_transport_is_not_wired(self) -> None:
        with self.assertRaises(Refusal) as caught:
            serve_private_stream()
        self.assertEqual(caught.exception.code, "stream_transport_not_enabled")

    def test_operator_cli_retains_and_lists_audit(self) -> None:
        world = self.world(grants=list(MODEL_GRANTS))
        operator = self.world("operator.retain", grants=["operator.retain"], store=world.store, root=world.root)
        payload = world.root / "capture.json"
        payload.write_text(json.dumps(CAPTURE), encoding="utf-8")
        env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO / "src")}
        retained = subprocess.run(
            [
                sys.executable,
                "-m",
                "odsp.operator",
                "retain",
                "--policy",
                str(operator.policy_path),
                "--evidence-root",
                str(world.store.root),
                "--payload",
                str(payload),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(retained.returncode, 0, retained.stderr)
        evidence_id = json.loads(retained.stdout)["evidence_id"]
        inspected = world.facade.call("capture_inspect", {"evidence_id": evidence_id})
        self.assertTrue(inspected["ok"])
        audit = subprocess.run(
            [
                sys.executable,
                "-m",
                "odsp.operator",
                "audit",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
            ],
            check=False,
            capture_output=True,
            text=True,
            env=env,
        )
        self.assertEqual(audit.returncode, 0, audit.stderr)
        self.assertIn("operator.retain", audit.stdout)
