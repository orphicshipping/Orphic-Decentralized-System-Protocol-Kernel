# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from odsp.facade import Facade
from odsp.isolation import INSTRUMENT_TIMEOUT_SECONDS, PROBE_TIMEOUT_SECONDS, IsolationFailure, InstrumentCrashed
from odsp.mcp_server import _PROTOCOL, _schemas
from odsp.pins import instrument_source
from odsp.policy import load_policy
from odsp.policy import PolicyError
from odsp.refusals import (
    ATTEMPT_LIMIT,
    CLOSED_SURFACE,
    INTERNAL_ERROR,
    JOURNAL_UNAVAILABLE,
    SELF_ADMISSION_FORBIDDEN,
    STORE_UNSAFE,
)
from odsp.store import CLAIM_TTL_SECONDS, MAX_ATTEMPTS_PER_PLAN, Store, owner_alive, process_start
from odsp.surface import ATTEMPT_KEY_PATTERN, NOTE_PATTERN
from tests.support import CAPTURE, INSTRUMENT, REPO, OdspTest


class ReviewFixTest(OdspTest):
    def test_launcher_ignores_a_shadow_module_in_cwd(self) -> None:
        world = self.world(grants=["capabilities.list"])
        shadow_root = world.root / "shadow"
        package = shadow_root / "odsp"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "mcp_server.py").write_text(
            "import sys\nsys.stderr.write('SHADOW\\n')\nraise SystemExit(9)\n",
            encoding="utf-8",
        )
        proc = subprocess.Popen(
            [str(REPO / "scripts" / "odsp-launch"), str(world.policy_path), str(world.store.root)],
            cwd=shadow_root,
            env={**os.environ, "ODSP_CANARY": "sekret"},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            assert proc.stderr is not None
            err = b""
            deadline = time.time() + 10
            while time.time() < deadline:
                if proc.poll() is not None:
                    err += proc.stderr.read()
                    self.fail(err.decode("utf-8", errors="replace"))
                line = proc.stderr.readline()
                err += line
                if b"ready" in line or b"SHADOW" in line:
                    break
            else:
                self.fail("launcher produced no ready line")
            self.assertNotIn(b"SHADOW", err)
            self.assertIn(b"ready", err)
        finally:
            if proc.stdin is not None and not proc.stdin.closed:
                proc.stdin.close()
            proc.kill()
            proc.wait(timeout=5)
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()

    def test_newline_delimited_mcp_exchange_and_malformed_lines(self) -> None:
        world = self.world(grants=["capabilities.list"])
        proc = subprocess.Popen(
            [
                sys.executable,
                "-P",
                "-m",
                "odsp.mcp_server",
                "--policy",
                str(world.policy_path),
                "--evidence-root",
                str(world.store.root),
            ],
            cwd="/",
            env={
                "PATH": "/usr/bin:/bin",
                "PYTHONPATH": str(REPO / "src"),
                "PYTHONUNBUFFERED": "1",
            },
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None and proc.stdout is not None

        def send_raw(payload: bytes) -> None:
            proc.stdin.write(payload if payload.endswith(b"\n") else payload + b"\n")
            proc.stdin.flush()

        def read() -> dict:
            ready, _, _ = select.select([proc.stdout], [], [], 5)
            self.assertTrue(ready, "server did not answer within 5s")
            line = proc.stdout.readline()
            self.assertTrue(line)
            self.assertNotIn(b"Content-Length", line)
            return json.loads(line.decode("utf-8"))

        try:
            send_raw(b"{")
            parse = read()
            self.assertEqual(parse["error"]["code"], -32700)
            send_raw(json.dumps([{"jsonrpc": "2.0", "id": 1, "method": "ping"}]).encode())
            batch = read()
            self.assertEqual(batch["error"]["code"], -32600)
            send_raw(json.dumps("not-an-object").encode())
            non_object = read()
            self.assertEqual(non_object["error"]["code"], -32600)
            send_raw(("[" * 40 + "]" * 40).encode())
            deep = read()
            self.assertEqual(deep["error"]["code"], -32700)
            send_raw(b" " * (_MAX_MESSAGE + 1))
            huge = read()
            self.assertEqual(huge["error"]["code"], -32700)
            send_raw(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 7,
                        "method": "initialize",
                        "params": {
                            "protocolVersion": "2025-06-18",
                            "capabilities": {},
                            "clientInfo": {"name": "spec", "version": "0"},
                        },
                    }
                ).encode()
            )
            initialized = read()
            self.assertEqual(initialized["id"], 7)
            self.assertEqual(initialized["result"]["protocolVersion"], _PROTOCOL)
            self.assertEqual(initialized["result"]["protocolVersion"], "2025-06-18")
            send_raw(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode())
            send_raw(json.dumps({"jsonrpc": "2.0", "id": 8, "method": "tools/list"}).encode())
            listed = read()
            names = [item["name"] for item in listed["result"]["tools"]]
            self.assertEqual(len(names), 12)
            self.assertIn("capabilities_list", names)
            self.assertNotIn("plan_admit", names)
            send_raw(
                json.dumps(
                    {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": ["not-an-object"]}
                ).encode()
            )
            invalid_params = read()
            self.assertEqual(invalid_params["id"], 4)
            self.assertEqual(invalid_params["error"]["code"], -32602)
            send_raw(json.dumps({"jsonrpc": "2.0", "id": 5, "result": {"ignored": True}}).encode())
            send_raw(json.dumps({"jsonrpc": "2.0", "id": 6, "method": "ping", "params": {}}).encode())
            pong = read()
            self.assertEqual(pong["id"], 6)
            self.assertIn("result", pong)
            send_raw(
                json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": 9,
                        "method": "tools/call",
                        "params": {"name": "capabilities_list", "arguments": {}},
                    }
                ).encode()
            )
            called = read()
            self.assertEqual(called["id"], 9)
            self.assertFalse(called["result"]["isError"])
        finally:
            if proc.stdin is not None and not proc.stdin.closed:
                proc.stdin.close()
            proc.kill()
            proc.wait(timeout=5)
            if proc.stdout is not None and not proc.stdout.closed:
                proc.stdout.close()
            if proc.stderr is not None and not proc.stderr.closed:
                proc.stderr.close()

    def test_creator_cannot_admit_and_operator_can(self) -> None:
        model = self.world()
        evidence_id = model.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = model.facade.call(
            "plan_create",
            {"instrument_id": INSTRUMENT, "evidence_ids": [evidence_id], "parameters": {"model": "identity"}},
        )
        self.assert_refusal(
            model.facade,
            "plan_admit",
            {"plan_id": created["plan_id"], "digest": created["digest"]},
            CLOSED_SURFACE,
        )
        mixed = write_mixed = model.root / "mixed.json"
        mixed.write_text(
            json.dumps(
                {
                    "schema": "odsp.launch_policy.v1",
                    "principal_id": "operator.mixed",
                    "operator_id": "operator.local",
                    "grants": ["plan.admit", "plan.create"],
                    "instruments": [INSTRUMENT],
                    "compare": {"summary": "covariance_trace"},
                }
            ),
            encoding="utf-8",
        )
        with self.assertRaises(PolicyError):
            load_policy(write_mixed)
        same = self.world("model.survey", grants=["plan.admit"], store=model.store, root=model.root)
        with self.assertRaises(Exception) as caught:
            same.facade.admit_plan(created["plan_id"], created["digest"])
        self.assertEqual(getattr(caught.exception, "code", None), SELF_ADMISSION_FORBIDDEN)
        admitted = self.operator_for(model).facade.admit_plan(created["plan_id"], created["digest"])
        self.assertEqual(admitted["status"], "admitted")
        sample = json.loads((REPO / "deploy" / "example-launch-policy.json").read_text(encoding="utf-8"))
        self.assertNotIn("plan.admit", sample["grants"])
        self.assertEqual(load_policy(REPO / "deploy" / "example-launch-policy.json").principal_id, "model.survey")
        operator = load_policy(REPO / "deploy" / "example-operator-policy.json")
        self.assertEqual(operator.grants, frozenset({"plan.admit"}))
        self.assertNotEqual(operator.principal_id, sample["principal_id"])

    def test_read_only_journal_does_not_run_or_retain(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = world.facade.call(
            "plan_create",
            {"instrument_id": INSTRUMENT, "evidence_ids": [evidence_id], "parameters": {"model": "identity"}},
        )
        self.operator_for(world).facade.admit_plan(created["plan_id"], created["digest"])
        original = world.store._append_jsonl

        def fail_append(_event: dict) -> int:
            raise OSError("disk full")

        world.store._append_jsonl = fail_append  # type: ignore[method-assign]
        before = [path for path in world.store.root.joinpath("blobs").rglob("*") if path.is_file()]
        try:
            self.assert_refusal(
                world.facade,
                "run_submit",
                {"plan_id": created["plan_id"], "attempt_key": "journal-blocked"},
                JOURNAL_UNAVAILABLE,
            )
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertIsNone(world.store.get_run("journal-blocked"))
        after = [path for path in world.store.root.joinpath("blobs").rglob("*") if path.is_file()]
        self.assertEqual(before, after)
        self.assertTrue(world.store.journal_consistent())

    def test_failed_jsonl_append_does_not_commit_sqlite(self) -> None:
        world = self.world(grants=["capabilities.list"])
        world.store.audit(
            principal_id="model.survey",
            kind="retain",
            tool="operator.retain",
            code=None,
            subject_digest=None,
            detail={"marker": "kept"},
        )
        self.assertTrue(world.store.journal_consistent())
        original = world.store._append_jsonl

        def fail_append(_event: dict) -> None:
            raise OSError("disk full")

        world.store._append_jsonl = fail_append  # type: ignore[method-assign]
        try:
            with self.assertRaises(Exception):
                world.store.audit(
                    principal_id="model.survey",
                    kind="refusal",
                    tool="capabilities_list",
                    code="missing_grant",
                    subject_digest=None,
                    detail={"marker": "lost"},
                )
        finally:
            world.store._append_jsonl = original  # type: ignore[method-assign]
        self.assertTrue(world.store.journal_consistent())
        markers = [event["detail"].get("marker") for event in world.store.audit_events()]
        self.assertEqual(markers, ["kept"])

    def test_unexpected_exception_is_audited(self) -> None:
        world = self.world(grants=["capabilities.list"])

        def boom(_arguments: dict) -> dict:
            raise RuntimeError("boom")

        world.facade._tool_capabilities_list = boom  # type: ignore[method-assign]
        self.assert_refusal(world.facade, "capabilities_list", {}, INTERNAL_ERROR)
        exceptions = [event["detail"].get("exception") for event in world.store.audit_events()]
        self.assertIn("RuntimeError", exceptions)

    def test_concurrent_attempt_runs_the_instrument_once(self) -> None:
        world = self.world()
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        created = world.facade.call(
            "plan_create",
            {"instrument_id": INSTRUMENT, "evidence_ids": [evidence_id], "parameters": {"model": "identity"}},
        )
        self.operator_for(world).facade.admit_plan(created["plan_id"], created["digest"])
        import odsp.facade as facade_module

        calls = {"n": 0}
        real = facade_module.run_instrument

        def wrapped(*args: object, **kwargs: object) -> dict:
            calls["n"] += 1
            time.sleep(0.3)
            return real(*args, **kwargs)

        facade_module.run_instrument = wrapped  # type: ignore[assignment]
        results: list[dict] = []
        errors: list[BaseException] = []

        def submit() -> None:
            try:
                results.append(
                    world.facade.call(
                        "run_submit",
                        {"plan_id": created["plan_id"], "attempt_key": "same-attempt"},
                    )
                )
            except BaseException as exc:  # noqa: BLE001 - the race must not raise IntegrityError
                errors.append(exc)

        try:
            threads = [threading.Thread(target=submit) for _ in range(4)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        finally:
            facade_module.run_instrument = real  # type: ignore[assignment]
        self.assertEqual(errors, [])
        self.assertEqual(calls["n"], 1)
        self.assertEqual(len(results), 4)
        self.assertEqual(len({item["result_id"] for item in results}), 1)

    def test_two_connections_lose_the_insert_without_raising(self) -> None:
        world = self.world(grants=["capabilities.list"])
        other = Store(world.store.root)
        self.addCleanup(other.close)
        outcomes = []

        def claim(store: Store) -> None:
            outcomes.append(
                store.claim_run(attempt_key="race", plan_digest="sha256:" + "ab" * 32, principal_id="model.survey")
            )

        threads = [threading.Thread(target=claim, args=(store,)) for store in (world.store, other)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        modes = [item[0] for item in outcomes]
        self.assertEqual(modes.count("execute"), 1)
        self.assertEqual(sorted(modes), ["execute", "wait"])

    def test_attempt_limit_and_claim_expiry(self) -> None:
        world = self.world(grants=["capabilities.list"])
        plan = "sha256:" + "cd" * 32
        for index in range(MAX_ATTEMPTS_PER_PLAN):
            mode, _created = world.store.claim_run(
                attempt_key=f"key-{index}",
                plan_digest=plan,
                principal_id="model.survey",
            )
            self.assertEqual(mode, "execute")
        with self.assertRaises(Exception) as caught:
            world.store.claim_run(attempt_key="key-extra", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(getattr(caught.exception, "code", None), ATTEMPT_LIMIT)
        world.store._db.execute(
            "UPDATE runs SET created_at = ? WHERE attempt_key = ?",
            ("2000-01-01T00:00:00Z", "key-0"),
        )
        mode, _created = world.store.claim_run(attempt_key="key-0", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(mode, "wait")
        self.assertGreaterEqual(
            CLAIM_TTL_SECONDS,
            2 * (PROBE_TIMEOUT_SECONDS + INSTRUMENT_TIMEOUT_SECONDS) + 10,
        )

    def test_helper_failure_on_the_instrument_path_is_isolation(self) -> None:
        import odsp.isolation as isolation

        helper = Path(tempfile.mkdtemp()) / "helper.py"
        helper.write_text(
            "import json, sys\n"
            "sys.stdout.write(json.dumps({'ok': False, 'origin': 'helper', 'detail': 'mount 22'}))\n"
            "raise SystemExit(2)\n",
            encoding="utf-8",
        )
        original = isolation._HELPER
        isolation._HELPER = helper
        try:
            with self.assertRaises(IsolationFailure):
                isolation._spawn(files={"covariance.py": "x"}, job={}, entry="covariance.py", timeout=10)
        finally:
            isolation._HELPER = original
        self.assertFalse(issubclass(IsolationFailure, InstrumentCrashed))

    def test_timeout_leaves_no_orphan(self) -> None:
        import odsp.isolation as isolation

        created: list[subprocess.Popen[bytes]] = []
        real_popen = isolation.subprocess.Popen

        def capturing(*args: object, **kwargs: object) -> subprocess.Popen[bytes]:
            proc = real_popen(*args, **kwargs)

            def expire(*_args: object, **_kwargs: object) -> tuple[bytes, bytes]:
                raise subprocess.TimeoutExpired(args, 1)

            proc.communicate = expire  # type: ignore[method-assign]
            created.append(proc)
            return proc

        original = isolation.subprocess.Popen
        isolation.subprocess.Popen = capturing  # type: ignore[assignment]
        try:
            with self.assertRaises(IsolationFailure):
                isolation._spawn(files={"probe.py": "x"}, job={}, entry="probe.py", timeout=1)
        finally:
            isolation.subprocess.Popen = original  # type: ignore[assignment]
        self.assertEqual(len(created), 1)
        self.assertIsNotNone(created[0].poll())

    def test_torn_write_and_symlink_store_are_refused(self) -> None:
        world = self.world(grants=["capabilities.list"])
        real_link = os.link

        def crash(*_args: object, **_kwargs: object) -> None:
            raise OSError("simulated crash before publish")

        os.link = crash  # type: ignore[assignment]
        try:
            with self.assertRaises(OSError):
                world.store.retain_observation(CAPTURE, operator_id="operator.local")
        finally:
            os.link = real_link
        blobs = world.store.root / "blobs"
        self.assertEqual([path for path in blobs.rglob("*") if path.is_file()], [])
        receipt = world.store.retain_observation(CAPTURE, operator_id="operator.local")
        blob = world.store.blob_path(receipt["digest"])
        self.assertTrue(blob.is_file())
        self.assertFalse(blob.is_symlink())
        root = Path(tempfile.mkdtemp())
        evidence = root / "evidence"
        evidence.mkdir()
        outside = root / "outside"
        outside.mkdir()
        os.symlink(outside, evidence / "blobs")
        with self.assertRaises(Exception) as caught:
            Store(evidence)
        self.assertEqual(getattr(caught.exception, "code", None), STORE_UNSAFE)
        live = self.world("model.swap", grants=["capabilities.list"])
        outside = live.root / "outside"
        outside.mkdir()
        blobs = live.store.root / "blobs"
        os.rmdir(blobs)
        os.symlink(outside, blobs)
        with self.assertRaises(Exception) as swapped:
            live.store.retain_observation(CAPTURE, operator_id="operator.local")
        self.assertEqual(getattr(swapped.exception, "code", None), STORE_UNSAFE)
        self.assertEqual(list(outside.iterdir()), [])

    def test_dead_owner_and_unknown_owner_are_held(self) -> None:
        from odsp.canonical import canonical_bytes

        world = self.world(grants=["capabilities.list"])
        plan = "sha256:" + "ef" * 32
        mode, created = world.store.claim_run(attempt_key="live", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(mode, "execute")
        self.assertTrue(owner_alive(json.loads(world.store.get_run("live")["detail"])))
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        start = None
        for _ in range(50):
            start = process_start(proc.pid)
            if start is not None:
                break
            time.sleep(0.02)
        self.assertIsNotNone(start)
        proc.kill()
        proc.wait(timeout=5)
        self.assertFalse(owner_alive({"phase": "claimed", "owner_pid": proc.pid, "owner_start": start}))
        world.store._db.execute(
            "UPDATE runs SET detail = ? WHERE attempt_key = ?",
            (
                canonical_bytes({"phase": "claimed", "owner_pid": proc.pid, "owner_start": start}).decode("ascii"),
                "live",
            ),
        )
        with self.assertRaises(Exception) as held:
            world.store.claim_run(attempt_key="live", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(getattr(held.exception, "code", None), "recovery_hold")
        released = world.store.release_recovery("live", actor="operator.review")
        self.assertEqual(released["status"], "claimed")
        self.assertEqual(released["owner"], "operator.review")
        self.assertNotEqual(world.store.get_run("live")["created_at"], created)
        mode, _fresh = world.store.claim_run(attempt_key="anon", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(mode, "execute")
        world.store._db.execute(
            "UPDATE runs SET detail = ? WHERE attempt_key = ?",
            (canonical_bytes({"phase": "claimed"}).decode("ascii"), "anon"),
        )
        mode, _again = world.store.claim_run(attempt_key="anon", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(mode, "wait")
        world.store._db.execute(
            "UPDATE runs SET created_at = ? WHERE attempt_key = ?",
            ("2000-01-01T00:00:00.000000Z", "anon"),
        )
        world.store._db.commit()
        with self.assertRaises(Exception) as expired:
            world.store.claim_run(attempt_key="anon", plan_digest=plan, principal_id="model.survey")
        self.assertEqual(getattr(expired.exception, "code", None), "recovery_hold")
        self.assertEqual(world.store.get_run("anon")["status"], "recovery_hold")

    def test_commit_failure_after_jsonl_append_is_rolled_back(self) -> None:
        import sqlite3

        world = self.world(grants=["capabilities.list"])
        world.store.audit(
            principal_id="model.survey",
            kind="retain",
            tool="operator.retain",
            code=None,
            subject_digest=None,
            detail={"marker": "kept"},
        )
        def boom() -> None:
            raise sqlite3.OperationalError("commit failed")

        world.store._commit_audit = boom  # type: ignore[method-assign]
        with self.assertRaises(Exception):
            world.store.audit(
                principal_id="model.survey",
                kind="refusal",
                tool="capabilities_list",
                code="missing_grant",
                subject_digest=None,
                detail={"marker": "lost"},
            )
        self.assertTrue(world.store.journal_consistent())
        markers = [event["detail"].get("marker") for event in world.store.audit_events()]
        self.assertEqual(markers, ["kept"])
        self.assertNotIn("lost", world.store.jsonl_path.read_text(encoding="utf-8"))

    def test_interpreter_paths_follow_the_running_version(self) -> None:
        import odsp.ns_helper as ns_helper

        source = (REPO / "src" / "odsp" / "ns_helper.py").read_text(encoding="utf-8")
        self.assertNotIn("python3.12", source)
        binary, stdlib = ns_helper.require_interpreter()
        self.assertEqual(binary, os.path.realpath(sys.executable))
        self.assertTrue(os.path.isfile(binary))
        self.assertFalse(os.path.islink(binary))
        self.assertTrue(os.path.isdir(stdlib))
        self.assertFalse(os.path.islink(stdlib))
        with self.assertRaises(SystemExit) as caught:
            saved = sys.stdout
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
            try:
                ns_helper.require_interpreter((3, 90))
            finally:
                sys.stdout.close()
                sys.stdout = saved
        self.assertEqual(caught.exception.code, 2)

    def test_canonical_bytes_are_pinned_with_the_instrument(self) -> None:
        import hashlib

        from odsp.canonical import canonical_bytes
        from odsp.pins import canonical_source

        pins = json.loads((REPO / "src" / "odsp" / "pins.json").read_text(encoding="utf-8"))
        self.assertTrue(pins["canonical"]["flagged"])
        self.assertTrue(pins["instruments"][0]["flagged"])
        self.assertEqual(pins["instruments"][0]["version"], "1.0.1")
        self.assertEqual(
            pins["canonical"]["sha256"],
            hashlib.sha256((REPO / "src" / "odsp" / "canonical.py").read_bytes()).hexdigest(),
        )
        shipped = canonical_source()
        self.assertIn("There is no second encoder", shipped)
        self.assertEqual(canonical_bytes({"a": 1}), b'{"a":1}')

    def test_schema_patterns_match_facade_rules(self) -> None:
        schemas = _schemas()
        self.assertFalse(schemas["run_get"]["additionalProperties"])
        self.assertEqual(schemas["run_get"]["properties"]["attempt_key"]["pattern"], ATTEMPT_KEY_PATTERN)
        self.assertEqual(schemas["review_request"]["properties"]["note"]["pattern"], NOTE_PATTERN)
        world = self.world()
        self.assert_refusal(world.facade, "run_get", {"attempt_key": "a..b"}, "model_supplied_path")
        evidence_id = world.store.retain_observation(CAPTURE, operator_id="operator.local")["digest"]
        self.assert_refusal(
            world.facade,
            "review_request",
            {"subject_id": evidence_id, "note": "see /tmp"},
            "model_supplied_path",
        )

    def test_instrument_source_does_not_reread_after_the_hash(self) -> None:
        original = Path.read_text

        def reject_reread(self: Path, *args: object, **kwargs: object) -> str:
            if self.name == "covariance.py":
                raise AssertionError("instrument source was reread")
            return original(self, *args, **kwargs)

        Path.read_text = reject_reread  # type: ignore[method-assign]
        try:
            text = instrument_source(INSTRUMENT)
        finally:
            Path.read_text = original  # type: ignore[method-assign]
        self.assertIn("physical.covariance_propagate", text)

    def test_canary_names_are_random_and_private(self) -> None:
        world = self.world(grants=["capabilities.list"])
        facade = Facade(world.facade.policy, world.store)
        first = facade._canary_paths()
        second = facade._canary_paths()
        self.assertNotEqual(first[0], second[0])
        self.assertNotIn("/tmp/odsp-host-canary", first[0])
        self.assertTrue(first[0].startswith(str(world.store.root / ".canaries")))
        self.assertEqual(os.stat(world.store.root / ".canaries").st_mode & 0o777, 0o700)


_MAX_MESSAGE = 1_000_000
