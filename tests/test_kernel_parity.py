# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
from pathlib import Path

from odsp.audit_chain import GENESIS, verify_lines
from odsp.covariance_artifact import covariance_identity, validate_covariance_artifact
from odsp.pilot_records import validate_run_structure
from odsp.registry import Operation, OperationRegistry, valid_operation_id
from tests.support import REPO, OdspTest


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


class KernelParityTest(OdspTest):
    def test_run_v1_accepts_missing_samples_and_refuses_nan(self) -> None:
        validate_run_structure(_run())
        bad = _run()
        bad["channels"]["x"]["values"][0] = float("nan")
        with self.assertRaises(ValueError):
            validate_run_structure(bad)

    def test_covariance_artifact_identity_and_psd(self) -> None:
        artifact = {
            "schema": "covariance-artifact.v1",
            "covariance_id": "sha256:" + ("00" * 32),
            "quantity_ids": ["e", "n"],
            "units": ["m", "m"],
            "frame": "ENU",
            "reference_values": [0, 0],
            "matrix": [[0.25, 0.0], [0.0, 0.25]],
            "method": "declared",
            "basis": {"kind": "coordinate", "id": "enu"},
            "provenance": {"provider": "odsp", "source_evidence_ids": [], "source_covariance_ids": []},
            "assumptions": ["declared"],
        }
        artifact["covariance_id"] = covariance_identity(artifact)
        validate_covariance_artifact(artifact)
        artifact["matrix"] = [[0.25, 1.0], [0.0, 0.25]]
        artifact["covariance_id"] = covariance_identity(artifact)
        with self.assertRaises(ValueError):
            validate_covariance_artifact(artifact)

    def test_operation_ids_accept_semver_and_reject_the_pilot_default_load(self) -> None:
        self.assertTrue(valid_operation_id("statistics.v1"))
        self.assertTrue(valid_operation_id("geo.crs_reproject@1.0.0"))
        self.assertFalse(valid_operation_id("geo.crs_reproject"))
        registry = OperationRegistry()
        registry.register(
            Operation("geo.crs_reproject@1.0.0", "analysis", lambda _run, _params: {}, lambda: {"provider": "odsp"})
        )
        self.assertEqual(registry.get("geo.crs_reproject@1.0.0").role, "analysis")

    def test_audit_chain_detects_tampering(self) -> None:
        world = self.world(grants=["capabilities.list"])
        world.store.audit(
            principal_id="model.survey",
            kind="refusal",
            tool="capabilities_list",
            code=None,
            subject_digest=None,
            detail={"marker": "chain"},
        )
        self.assertTrue(world.store.journal_consistent())
        lines = world.store.jsonl_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(verify_lines(lines), world.store._head_hash())
        self.assertNotEqual(json.loads(lines[0])["previous_hash"], "")
        self.assertEqual(json.loads(lines[0])["previous_hash"], GENESIS)
        raw = bytearray(world.store.jsonl_path.read_bytes())
        raw[-4] ^= 1
        world.store.jsonl_path.write_bytes(raw)
        self.assertFalse(world.store.journal_consistent())

    def test_closed_surface_catalogs_match_the_model_tools(self) -> None:
        from odsp.surface import TOOLS

        catalog = json.loads((REPO / "deploy" / "model-catalog.json").read_text(encoding="utf-8"))
        capability = json.loads((REPO / "deploy" / "capability-map.json").read_text(encoding="utf-8"))
        plug = json.loads((REPO / "deploy" / "plug-in.json").read_text(encoding="utf-8"))
        self.assertEqual(catalog["tools"], list(TOOLS))
        self.assertEqual(capability["tools"], list(TOOLS))
        self.assertNotIn("plan_admit", catalog["tools"])
        self.assertEqual(plug["transport"], "newline-delimited-stdio")
        self.assertTrue((Path(REPO) / "docs" / "DECISIONS.md").is_file())
