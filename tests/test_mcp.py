# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time

from odsp.surface import TOOLS
from tests.support import CAPTURE, INSTRUMENT, REPO, OdspTest


class McpClientTest(OdspTest):
    def test_closed_surface_refusals_and_one_run(self) -> None:
        world = self.world()
        from odsp.model_client import ModelClient

        client = ModelClient.launch(
            policy=world.policy_path,
            evidence_root=world.store.root,
            pythonpath=str(REPO / "src"),
        )
        try:
            names = client.list_tools()
            self.assertEqual(names, list(TOOLS))
            self.assertNotIn("shell", names)
            self.assertNotIn("evidence_put", names)
            evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
            created = client.call(
                "plan_create",
                {
                    "instrument_id": INSTRUMENT,
                    "evidence_ids": [evidence_id],
                    "parameters": {"model": "scale_half"},
                },
            )
            self.assertFalse(created["_is_error"])
            self.assertFalse(created["admitted"])
            refused = client.call("run_submit", {"plan_id": created["plan_id"], "attempt_key": "mcp-1"})
            self.assertTrue(refused["_is_error"])
            self.assertEqual(refused["code"], "unadmitted_plan")
            self.assertTrue(refused["final"])
            mismatch = client.call(
                "plan_admit",
                {"plan_id": created["plan_id"], "digest": "sha256:" + ("ab" * 32)},
            )
            self.assertEqual(mismatch["code"], "closed_surface")
            path = client.call("evidence_get", {"evidence_id": "/etc/passwd"})
            self.assertEqual(path["code"], "model_supplied_path")
            endpoint = client.call(
                "plan_create",
                {
                    "instrument_id": INSTRUMENT,
                    "evidence_ids": [evidence_id],
                    "parameters": {"endpoint": "https://example.test/maps"},
                },
            )
            self.assertEqual(endpoint["code"], "model_supplied_endpoint")
            write = client.call("evidence_put", {"payload": {}})
            self.assertEqual(write["code"], "write_forbidden")
            actuate = client.call("actuate", {})
            self.assertEqual(actuate["code"], "actuation_forbidden")
            identity = client.call("capabilities_list", {"agent_id": "spoofed", "owner": "spoofed"})
            self.assertEqual(identity["code"], "untrusted_identity_field")
            self_admit = client.call("plan_admit", {"plan_id": created["plan_id"], "digest": created["digest"]})
            self.assertEqual(self_admit["code"], "closed_surface")
            operator = self.operator_for(world)
            operator_client = ModelClient.launch(
                policy=operator.policy_path,
                evidence_root=world.store.root,
                pythonpath=str(REPO / "src"),
            )
            try:
                still_closed = operator_client.call(
                    "plan_admit",
                    {"plan_id": created["plan_id"], "digest": created["digest"]},
                )
                self.assertEqual(still_closed["code"], "closed_surface")
                self.assertNotIn("plan_admit", operator_client.list_tools())
            finally:
                operator_client.close()
            admitted = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "odsp.operator",
                    "admit",
                    "--policy",
                    str(operator.policy_path),
                    "--evidence-root",
                    str(world.store.root),
                    "--plan-id",
                    created["plan_id"],
                    "--digest",
                    created["digest"],
                ],
                check=False,
                capture_output=True,
                text=True,
                env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(REPO / "src")},
            )
            self.assertEqual(admitted.returncode, 0, admitted.stderr)
            self.assertEqual(json.loads(admitted.stdout)["status"], "admitted")
            run = client.call("run_submit", {"plan_id": created["plan_id"], "attempt_key": "mcp-1"})
            self.assertEqual(run["status"], "succeeded")
            self.assertFalse(run["admitted_as_evidence"])
            got = client.call("evidence_get", {"evidence_id": run["result_id"]})
            self.assertEqual(got["payload"]["stations"][0]["mean_m"], [4.0, 2.0, 1.0])
            replay = client.call("run_submit", {"plan_id": created["plan_id"], "attempt_key": "mcp-1"})
            self.assertTrue(replay["replay"])
            self.assertEqual(replay["result_id"], run["result_id"])
            compared = client.call("compare", {"left_id": run["result_id"], "right_id": run["result_id"]})
            self.assertEqual(compared["delta"]["A"], 0.0)
            review = client.call("review_request", {"subject_id": run["result_id"], "note": "held for a person"})
            self.assertEqual(review["status"], "pending")
            status = client.call("review_status", {"review_id": review["review_id"]})
            self.assertEqual(status["status"], "pending")
            narrow = self.world("model.narrow", grants=["capabilities.list"], store=world.store, root=world.root)
            from odsp.model_client import ModelClient as Client

            narrow_client = Client.launch(
                policy=narrow.policy_path,
                evidence_root=world.store.root,
                pythonpath=str(REPO / "src"),
            )
            try:
                missing = narrow_client.call("evidence_list", {})
                self.assertEqual(missing["code"], "missing_grant")
                self.assertTrue(missing["final"])
            finally:
                narrow_client.close()
        finally:
            client.close()

    def test_official_mcp_sdk_client_lists_the_model_surface(self) -> None:
        """Pinned test-only client: mcp==2.3.0 speaks newline-delimited stdio."""
        from mcp import Client
        from mcp.client.stdio import StdioServerParameters

        world = self.world(grants=["capabilities.list"])

        async def exchange() -> None:
            params = StdioServerParameters(
                command=sys.executable,
                args=[
                    "-P",
                    "-m",
                    "odsp.mcp_server",
                    "--policy",
                    str(world.policy_path),
                    "--evidence-root",
                    str(world.store.root),
                ],
                env={
                    "PATH": "/usr/bin:/bin",
                    "PYTHONPATH": str(REPO / "src"),
                    "PYTHONUNBUFFERED": "1",
                },
                cwd="/",
            )
            async with Client(params, mode="legacy", cache=None) as client:
                listed = await client.list_tools()
                names = [tool.name for tool in listed.tools]
                self.assertEqual(len(names), 12)
                self.assertNotIn("plan_admit", names)
                self.assertIn("capabilities_list", names)
                called = await client.call_tool("capabilities_list", {})
                self.assertFalse(called.is_error)
                refused = await client.call_tool(
                    "plan_admit",
                    {"plan_id": "sha256:" + ("ab" * 32), "digest": "sha256:" + ("ab" * 32)},
                )
                self.assertTrue(refused.is_error)
                self.assertIn("closed_surface", refused.content[0].text)

        asyncio.run(exchange())

    def test_launcher_scrubs_the_server_environment(self) -> None:
        world = self.world()
        env = os.environ.copy()
        env["ODSP_CANARY"] = "sekret"
        env["AWS_SECRET_ACCESS_KEY"] = "sekret"
        proc = subprocess.Popen(
            [str(REPO / "scripts" / "odsp-launch"), str(world.policy_path), str(world.store.root)],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.time() + 10
            err = b""
            assert proc.stderr is not None
            while time.time() < deadline:
                if proc.poll() is not None:
                    err += proc.stderr.read()
                    self.fail(err.decode("utf-8", errors="replace"))
                line = proc.stderr.readline()
                err += line
                if b"ready" in line:
                    break
            else:
                self.fail("launcher did not become ready")
            with open(f"/proc/{proc.pid}/environ", "rb") as environ:
                raw = environ.read()
            text = raw.replace(b"\x00", b"\n").decode()
            self.assertNotIn("ODSP_CANARY", text)
            self.assertNotIn("AWS_SECRET_ACCESS_KEY", text)
            self.assertNotIn("sekret", text)
        finally:
            if proc.stdin is not None and not proc.stdin.closed:
                proc.stdin.close()
            proc.kill()
            proc.wait(timeout=5)
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()
