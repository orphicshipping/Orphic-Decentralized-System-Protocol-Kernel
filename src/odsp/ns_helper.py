# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Companion setup inside a fresh user, mount, pid, and net namespace.

This process is started by the kernel through a fixed argv. It is not an MCP
tool. It bind-mounts the interpreter tree read-only, hides the rest of the
host, then execs a pinned script. It never falls back to running that script
on the host.
"""

from __future__ import annotations

import ctypes
import json
import os
import sys

MS_NOSUID = 2
MS_NODEV = 4
MS_BIND = 4096
MS_RDONLY = 1
MS_REMOUNT = 32

_LIBC = ctypes.CDLL("libc.so.6", use_errno=True)
_LIBC.mount.argtypes = [
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_ulong,
    ctypes.c_void_p,
]
_LIBC.mount.restype = ctypes.c_int

_ALLOWED_FILES = {"covariance.py", "probe.py"}
_SCRUBBED = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "PYTHONNOUSERSITE": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONSAFEPATH": "1",
    "HOME": "/tmp",
    "TMPDIR": "/tmp",
}


def fail(detail: str) -> None:
    sys.stdout.write(json.dumps({"ok": False, "detail": detail[:300]}))
    raise SystemExit(2)


def mount(source: bytes, target: str, fstype: bytes | None, flags: int, data: bytes | None = None) -> None:
    result = _LIBC.mount(source, target.encode(), fstype, flags, data)
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), target)


def bind_readonly(source: str, target: str) -> None:
    os.makedirs(target, exist_ok=True)
    mount(source.encode(), target, None, MS_BIND)
    mount(source.encode(), target, None, MS_BIND | MS_REMOUNT | MS_RDONLY)


def main() -> None:
    request = json.load(sys.stdin)
    if set(request) != {"root", "files", "job", "entry"}:
        fail("helper request shape")
    root = request["root"]
    if not isinstance(root, str) or not root.startswith("/tmp/odsp-ns-"):
        fail("helper root")
    suffix = root.removeprefix("/tmp/odsp-ns-")
    if not suffix or not suffix.replace("_", "").isalnum() or "/" in suffix:
        fail("helper root")
    if not os.path.isdir(root):
        fail("helper root missing")
    files = request["files"]
    if not isinstance(files, dict) or set(files) - _ALLOWED_FILES:
        fail("helper files")
    entry = request["entry"]
    if entry not in _ALLOWED_FILES or entry not in files:
        fail("helper entry")
    for name in ("usr", "lib", "lib64", "tmp", "proc", "app"):
        os.makedirs(os.path.join(root, name), exist_ok=True)
    try:
        bind_readonly("/usr", os.path.join(root, "usr"))
        bind_readonly("/lib", os.path.join(root, "lib"))
        bind_readonly("/lib64", os.path.join(root, "lib64"))
        mount(b"proc", os.path.join(root, "proc"), b"proc", 0)
        mount(b"tmpfs", os.path.join(root, "tmp"), b"tmpfs", MS_NOSUID | MS_NODEV, b"size=32m")
    except OSError as exc:
        fail(f"mount {exc.errno}")
    app = os.path.join(root, "app")
    for name, text in files.items():
        if not isinstance(text, str):
            fail("helper file type")
        destination = os.path.join(app, name)
        with open(destination, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(destination, 0o444)
    job_path = os.path.join(app, "job.json")
    with open(job_path, "w", encoding="utf-8") as handle:
        json.dump(request["job"], handle)
    os.chmod(job_path, 0o444)
    os.chroot(root)
    os.chdir("/")
    os.execve("/usr/bin/python3", ["/usr/bin/python3", "-I", "-B", f"/app/{entry}"], _SCRUBBED)
    fail("exec")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        fail("helper exception")
