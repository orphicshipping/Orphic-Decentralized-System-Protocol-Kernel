# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later

from __future__ import annotations

import subprocess

from tests.support import REPO, OdspTest


class SeccompTest(OdspTest):
    def test_seccomp_is_not_applied_and_the_trace_is_a_draft(self) -> None:
        helper = (REPO / "src" / "odsp" / "ns_helper.py").read_text(encoding="utf-8")
        self.assertNotIn("SECCOMP", helper)
        self.assertNotIn("seccomp", helper)
        script = REPO / "scripts" / "trace-seccomp.sh"
        text = script.read_text(encoding="utf-8")
        self.assertIn("BLOCKED", text)
        self.assertIn("strace", text)
        self.assertNotIn("prctl", text)
        result = subprocess.run(["/bin/sh", str(script), "/tmp/odsp-syscall-draft.txt"], check=False, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("BLOCKED", result.stdout + result.stderr)
