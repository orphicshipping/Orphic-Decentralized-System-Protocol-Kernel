# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a pinned companion. Refuse when namespace isolation cannot be shown."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from odsp.refusals import ISOLATION_UNAVAILABLE, Refusal

_HELPER = Path(__file__).resolve().with_name("ns_helper.py")
_UNSHARE = "/usr/bin/unshare"
_PYTHON = "/usr/bin/python3"
_PARENT_ENV = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "PYTHONNOUSERSITE": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "HOME": "/tmp",
}
_ALLOWED_CHILD_ENV = frozenset(
    {
        "PATH",
        "LANG",
        "LC_ALL",
        "PYTHONNOUSERSITE",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONSAFEPATH",
        "HOME",
        "TMPDIR",
    }
)
_ROOT_ENTRIES = frozenset({"usr", "lib", "lib64", "tmp", "proc", "app"})

_PROBE = r"""
import json, os
report = {
    "ok": True,
    "uid": os.getuid(),
    "pid": os.getpid(),
    "env": sorted(os.environ),
    "visible": [],
    "root_entries": sorted(os.listdir("/")),
    "usr_writable": False,
    "net_interfaces": [],
}
job = json.load(open("/app/job.json", encoding="utf-8"))
for path in job.get("paths", []):
    if os.path.exists(path):
        report["visible"].append(path)
try:
    names = []
    for line in open("/proc/net/dev", encoding="utf-8"):
        if ":" not in line or line.startswith("Inter") or line.startswith(" face"):
            continue
        names.append(line.split(":", 1)[0].strip())
    report["net_interfaces"] = names
except OSError:
    report["net_interfaces"] = ["unreadable"]
try:
    open("/usr/odsp-write-probe", "w").close()
    report["usr_writable"] = True
except OSError:
    report["usr_writable"] = False
json.dump(report, __import__("sys").stdout)
"""


class IsolationFailure(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def assert_isolated(canary_paths: list[str]) -> dict[str, Any]:
    try:
        report = _spawn(
            files={"probe.py": _PROBE},
            job={"paths": canary_paths},
            entry="probe.py",
            timeout=20,
        )
    except IsolationFailure as exc:
        raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.") from exc
    if not _report_ok(report):
        raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.")
    return report


def run_instrument(source: str, job: dict[str, Any], *, canary_paths: list[str]) -> dict[str, Any]:
    assert_isolated(canary_paths)
    try:
        return _spawn(
            files={"covariance.py": source},
            job=job,
            entry="covariance.py",
            timeout=20,
        )
    except IsolationFailure as exc:
        raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.") from exc


class InstrumentCrashed(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def _parse_object(stdout: str) -> dict[str, Any] | None:
    try:
        parsed = json.loads(stdout)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    return parsed


def _report_ok(report: dict[str, Any]) -> bool:
    if report.get("ok") is not True:
        return False
    if report.get("uid") != 0 or report.get("pid") != 1:
        return False
    if set(report.get("env") or []) - _ALLOWED_CHILD_ENV:
        return False
    if report.get("visible"):
        return False
    if set(report.get("root_entries") or []) - _ROOT_ENTRIES:
        return False
    if report.get("usr_writable") is not False:
        return False
    if report.get("net_interfaces") != ["lo"]:
        return False
    return True


def _spawn(*, files: dict[str, str], job: dict[str, Any], entry: str, timeout: int) -> dict[str, Any]:
    if not os.path.isfile(_UNSHARE) or not os.path.isfile(_PYTHON) or not _HELPER.is_file():
        raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.")
    root = tempfile.mkdtemp(prefix="odsp-ns-", dir="/tmp")
    payload = json.dumps({"root": root, "files": files, "job": job, "entry": entry}).encode("utf-8")
    try:
        try:
            proc = subprocess.run(
                [
                    _UNSHARE,
                    "--user",
                    "--map-root-user",
                    "--mount",
                    "--pid",
                    "--fork",
                    "--net",
                    "--mount-proc",
                    _PYTHON,
                    "-I",
                    "-B",
                    str(_HELPER),
                ],
                input=payload,
                capture_output=True,
                timeout=timeout,
                env=_PARENT_ENV,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise IsolationFailure(type(exc).__name__) from exc
        stdout = proc.stdout.decode("utf-8", errors="replace")
        parsed = _parse_object(stdout)
        if proc.returncode != 0:
            if entry == "covariance.py" and parsed is not None and parsed.get("ok") is False:
                raise InstrumentCrashed(str(parsed.get("detail", "invalid_job"))[:120])
            detail = stdout[:300] or proc.stderr.decode("utf-8", errors="replace")[:300]
            raise IsolationFailure(detail or f"exit {proc.returncode}")
        if parsed is None:
            raise IsolationFailure("companion output was not json")
        return parsed
    finally:
        shutil.rmtree(root, ignore_errors=True)
