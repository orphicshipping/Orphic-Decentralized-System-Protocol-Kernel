# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Run a pinned companion. Refuse when namespace isolation cannot be shown."""

from __future__ import annotations

import json
import os
import signal
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from odsp.refusals import ISOLATION_UNAVAILABLE, Refusal

_HELPER = Path(__file__).resolve().with_name("ns_helper.py")
_UNSHARE = "/usr/bin/unshare"
_PYTHON = "/usr/bin/python3"


def _helper_python() -> str:
    """The helper must be the same interpreter the suite is running.

    A 3.13 job installs a 3.13 pyproj wheel. Launching the helper with
    /usr/bin/python3 would sandbox 3.12 and fail to load that wheel.
    """
    candidate = os.path.realpath(sys.executable)
    if os.path.isfile(candidate) and not os.path.islink(candidate):
        return candidate
    return _PYTHON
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
        "PYTHONHASHSEED",
        "PYTHONPATH",
        "HOME",
        "TMPDIR",
    }
)
_ROOT_ENTRIES = frozenset({"usr", "lib", "lib64", "tmp", "proc", "app", "dev"})
_ZERO_CAP = "0000000000000000"
# Wall-clock ceilings. The 5s CPU rlimit does not bound these.
PROBE_TIMEOUT_SECONDS = 20
INSTRUMENT_TIMEOUT_SECONDS = 20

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
    "cap_eff": "",
    "cap_bnd": "",
    "no_new_privs": "",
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
    open("/usr/bin/odsp-write-probe", "w").close()
    report["usr_writable"] = True
except OSError:
    report["usr_writable"] = False
for line in open("/proc/self/status", encoding="utf-8"):
    if line.startswith("CapEff:"):
        report["cap_eff"] = line.split()[1]
    elif line.startswith("CapBnd:"):
        report["cap_bnd"] = line.split()[1]
    elif line.startswith("NoNewPrivs:"):
        report["no_new_privs"] = line.split()[1]
json.dump(report, __import__("sys").stdout)
"""


class IsolationFailure(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


def user_namespace_block() -> str | None:
    """Return a BLOCKED reason when this kernel refuses user namespaces.

    Ubuntu 24.04 AppArmor can deny unshare(CLONE_NEWUSER). Callers that are
    tests must skip with this string. Production still refuses the run.
    """
    if not os.path.isfile(_UNSHARE):
        return "BLOCKED /usr/bin/unshare is not installed"
    try:
        probe = subprocess.run(
            [_UNSHARE, "--user", "--map-root-user", "--", "true"],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return "BLOCKED user namespace probe failed: " + str(exc)[:180]
    if probe.returncode == 0:
        return None
    detail = (probe.stderr or probe.stdout or b"").decode("utf-8", "replace").strip()
    return "BLOCKED user namespace refused (" + str(probe.returncode) + "): " + detail[:180]


def assert_isolated(canary_paths: list[str]) -> dict[str, Any]:
    try:
        report = _spawn(
            files={"probe.py": _PROBE},
            job={"paths": canary_paths},
            entry="probe.py",
            timeout=PROBE_TIMEOUT_SECONDS,
        )
    except IsolationFailure as exc:
        raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.") from exc
    if not _report_ok(report):
        raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.")
    return report


def run_instrument(
    source: str,
    job: dict[str, Any],
    *,
    canary_paths: list[str],
    entry: str = "covariance.py",
    pyproj_prefix: str | None = None,
) -> dict[str, Any]:
    assert_isolated(canary_paths)
    # The pin covers every file copied into the sandbox, including the encoder.
    from odsp.pins import canonical_source

    shipped_canonical = canonical_source()
    try:
        return _spawn(
            files={entry: source, "canonical.py": shipped_canonical},
            job=job,
            entry=entry,
            timeout=INSTRUMENT_TIMEOUT_SECONDS,
            pyproj_prefix=pyproj_prefix,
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
    allowed_root = set(_ROOT_ENTRIES)
    interpreter_top = Path(os.path.realpath(sys.executable)).parts[1]
    allowed_root.add(interpreter_top)
    if set(report.get("root_entries") or []) - allowed_root:
        return False
    if report.get("usr_writable") is not False:
        return False
    if report.get("net_interfaces") != ["lo"]:
        return False
    if report.get("cap_eff") != _ZERO_CAP or report.get("cap_bnd") != _ZERO_CAP:
        return False
    if report.get("no_new_privs") != "1":
        return False
    return True


def _kill_group(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    try:
        proc.wait(timeout=2)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)


def _spawn(
    *,
    files: dict[str, str],
    job: dict[str, Any],
    entry: str,
    timeout: int,
    pyproj_prefix: str | None = None,
) -> dict[str, Any]:
    if not os.path.isfile(_UNSHARE) or not os.path.isfile(_helper_python()) or not _HELPER.is_file():
        raise Refusal(ISOLATION_UNAVAILABLE, "Companion isolation is unavailable.")
    root = tempfile.mkdtemp(prefix="odsp-ns-", dir="/tmp")
    payload = json.dumps(
        {"root": root, "files": files, "job": job, "entry": entry, "pyproj_prefix": pyproj_prefix}
    ).encode("utf-8")
    proc: subprocess.Popen[bytes] | None = None
    try:
        proc = subprocess.Popen(
            [
                _UNSHARE,
                "--user",
                "--map-root-user",
                "--mount",
                "--pid",
                "--fork",
                "--kill-child",
                "--net",
                "--mount-proc",
                _helper_python(),
                "-I",
                "-B",
                str(_HELPER),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=_PARENT_ENV,
            start_new_session=True,
        )
        try:
            stdout_b, stderr_b = proc.communicate(payload, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _kill_group(proc)
            raise IsolationFailure("timeout") from exc
        except OSError as exc:
            _kill_group(proc)
            raise IsolationFailure(type(exc).__name__) from exc
        stdout = stdout_b.decode("utf-8", errors="replace")
        parsed = _parse_object(stdout)
        if proc.returncode != 0:
            # Helper and namespace failures use origin "helper", including a
            # mount failure while the requested entry is the instrument.
            # Only the instrument's own invalid output is a crash.
            if parsed is not None and parsed.get("origin") == "instrument":
                raise InstrumentCrashed(str(parsed.get("detail", "invalid_job"))[:120])
            detail = stdout[:300] or stderr_b.decode("utf-8", errors="replace")[:300]
            raise IsolationFailure(detail or f"exit {proc.returncode}")
        if parsed is None:
            raise IsolationFailure("companion output was not json")
        return parsed
    finally:
        if proc is not None:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None and not stream.closed:
                    stream.close()
        shutil.rmtree(root, ignore_errors=True)
