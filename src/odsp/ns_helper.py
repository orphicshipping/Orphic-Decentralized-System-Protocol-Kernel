# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Companion setup inside a fresh user, mount, pid, and net namespace.

This process is started by the kernel through a fixed argv. It is not an MCP
tool. It builds a minimal read-only root (the Python interpreter, its standard
library, and the libraries those need), pivot_roots into it, unmounts the old
root, drops privileges, then execs a pinned script. It never falls back to
running that script on the host.

Seccomp is not applied. A filter that still lets this CPython build run needs
a reviewed syscall allowlist; inventing one here would either break the
instrument or pretend to confine it. That step is BLOCKED on that allowlist.
"""

from __future__ import annotations

import ctypes
import json
import os
import resource
import sys

MS_NOSUID = 2
MS_NODEV = 4
MS_BIND = 4096
MS_RDONLY = 1
MS_REMOUNT = 32
MS_REC = 16384
MS_PRIVATE = 1 << 18
MNT_DETACH = 2
PR_CAPBSET_DROP = 24
PR_SET_NO_NEW_PRIVS = 38
_CAP_VERSION_3 = 0x20080522

_LIBC = ctypes.CDLL("libc.so.6", use_errno=True)
_LIBC.mount.argtypes = [
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_char_p,
    ctypes.c_ulong,
    ctypes.c_void_p,
]
_LIBC.mount.restype = ctypes.c_int
_LIBC.umount2.argtypes = [ctypes.c_char_p, ctypes.c_int]
_LIBC.umount2.restype = ctypes.c_int
_LIBC.pivot_root.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
_LIBC.pivot_root.restype = ctypes.c_int
_LIBC.prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
_LIBC.prctl.restype = ctypes.c_int
_LIBC.syscall.restype = ctypes.c_long
_LIBC.syscall.argtypes = [ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]

_ALLOWED_FILES = {
    "covariance.py",
    "probe.py",
    "canonical.py",
    "crs_reproject.py",
    "control_reconcile.py",
    "epoch_change.py",
    "band_index.py",
    "cloud_qa.py",
    "scene_control.py",
}
_PYPROJ_SYSTEM_LIBS = (
    "/lib/x86_64-linux-gnu/libstdc++.so.6",
    "/lib/x86_64-linux-gnu/libgcc_s.so.1",
    "/lib/x86_64-linux-gnu/libpthread.so.0",
    "/lib/x86_64-linux-gnu/libdl.so.2",
)
_BIND_LIBS = (
    "/lib/x86_64-linux-gnu/libc.so.6",
    "/lib/x86_64-linux-gnu/libm.so.6",
    "/lib/x86_64-linux-gnu/libpthread.so.0",
    "/lib/x86_64-linux-gnu/libdl.so.2",
    "/lib/x86_64-linux-gnu/libutil.so.1",
    "/lib/x86_64-linux-gnu/librt.so.1",
    "/lib/x86_64-linux-gnu/libz.so.1",
    "/lib/x86_64-linux-gnu/libexpat.so.1",
    "/lib/x86_64-linux-gnu/libcrypto.so.3",
    "/lib64/ld-linux-x86-64.so.2",
    "/dev/urandom",
)
_SCRUBBED = {
    "PATH": "/usr/bin:/bin",
    "LANG": "C.UTF-8",
    "LC_ALL": "C.UTF-8",
    "PYTHONNOUSERSITE": "1",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONSAFEPATH": "1",
    "PYTHONHASHSEED": "0",
    "PYTHONPATH": "/app",
    "HOME": "/tmp",
    "TMPDIR": "/tmp",
}


class _CapHeader(ctypes.Structure):
    _fields_ = [("version", ctypes.c_uint32), ("pid", ctypes.c_int)]


class _CapData(ctypes.Structure):
    _fields_ = [
        ("effective", ctypes.c_uint32),
        ("permitted", ctypes.c_uint32),
        ("inheritable", ctypes.c_uint32),
    ]


def interpreter_layout(version: tuple[int, int]) -> tuple[str, str]:
    major, minor = version
    return (f"/usr/bin/python{major}.{minor}", f"/usr/lib/python{major}.{minor}")


def _real_file(path: str) -> bool:
    return os.path.isfile(path) and not os.path.islink(path)


def _real_dir(path: str) -> bool:
    return os.path.isdir(path) and not os.path.islink(path)


def require_interpreter(version: tuple[int, int] | None = None) -> tuple[str, str]:
    """Bind the interpreter that is actually running. Missing paths fail closed.

    A non-system Python (a relocated build, a versioned path that is a symlink)
    is accepted when its real binary and real stdlib match the requested version.
    """
    if version is None:
        version = (sys.version_info.major, sys.version_info.minor)
    major, minor = version
    if (sys.version_info.major, sys.version_info.minor) == version:
        binary = os.path.realpath(sys.executable)
        stdlib = os.path.realpath(os.path.join(sys.base_prefix, "lib", f"python{major}.{minor}"))
        if _real_file(binary) and _real_dir(stdlib):
            return binary, stdlib
    binary, stdlib = interpreter_layout(version)
    if not _real_file(binary) or not _real_dir(stdlib):
        fail("interpreter missing")
    return binary, stdlib


def fail(detail: str) -> None:
    sys.stdout.write(json.dumps({"ok": False, "origin": "helper", "detail": detail[:300]}))
    raise SystemExit(2)


def mount(source: bytes, target: str, fstype: bytes | None, flags: int, data: bytes | None = None) -> None:
    result = _LIBC.mount(source, target.encode(), fstype, flags, data)
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), target)


def bind_readonly(source: str, target: str) -> None:
    real = os.path.realpath(source)
    parent = os.path.dirname(target)
    os.makedirs(parent, exist_ok=True)
    if os.path.isdir(real):
        os.makedirs(target, exist_ok=True)
    elif not os.path.exists(target):
        open(target, "ab").close()
    mount(real.encode(), target, None, MS_BIND)
    mount(real.encode(), target, None, MS_BIND | MS_REMOUNT | MS_RDONLY)


def _bind_pyproj(root: str, prefix: object) -> None:
    if prefix is None:
        return
    if not isinstance(prefix, str) or not prefix.startswith("/") or ".." in prefix.split("/"):
        fail("pyproj prefix")
    if os.path.islink(prefix) or not os.path.isdir(prefix):
        fail("pyproj prefix")
    database = os.path.join(prefix, "pyproj", "proj_dir", "share", "proj", "proj.db")
    if os.path.islink(database) or not os.path.isfile(database):
        fail("proj data")
    bind_readonly(prefix, root + prefix)
    for library in _PYPROJ_SYSTEM_LIBS:
        bind_readonly(library, root + library)


def drop_privileges() -> None:
    if _LIBC.prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        fail("no_new_privs")
    for cap in range(64):
        _LIBC.prctl(PR_CAPBSET_DROP, cap, 0, 0, 0)
    header = _CapHeader(_CAP_VERSION_3, 0)
    data = (_CapData * 2)()
    if _LIBC.syscall(126, ctypes.byref(header), ctypes.byref(data)) != 0:
        fail("capset")
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (5, 5))
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_FSIZE, (16 * 1024 * 1024, 16 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_NPROC, (16, 16))
    except (ValueError, OSError):
        fail("rlimit")


def main() -> None:
    request = json.load(sys.stdin)
    if set(request) != {"root", "files", "job", "entry", "pyproj_prefix"}:
        fail("helper request shape")
    root = request["root"]
    if not isinstance(root, str) or not root.startswith("/tmp/odsp-ns-"):
        fail("helper root")
    suffix = root.removeprefix("/tmp/odsp-ns-")
    if not suffix or not suffix.replace("_", "").isalnum() or "/" in suffix:
        fail("helper root")
    if not os.path.isdir(root) or os.path.islink(root):
        fail("helper root missing")
    files = request["files"]
    if not isinstance(files, dict) or set(files) - _ALLOWED_FILES:
        fail("helper files")
    entry = request["entry"]
    if entry not in _ALLOWED_FILES or entry not in files:
        fail("helper entry")
    binary, stdlib = require_interpreter()
    try:
        if _LIBC.mount(b"none", b"/", None, MS_REC | MS_PRIVATE, None) != 0:
            fail("mount private")
        os.makedirs(root + "/put_old", exist_ok=True)
        mount(root.encode(), root, None, MS_BIND)
        for path in (binary, *_BIND_LIBS):
            bind_readonly(path, root + path)
        bind_readonly(stdlib, root + stdlib)
        for name in ("tmp", "proc", "app"):
            os.makedirs(os.path.join(root, name), exist_ok=True)
        mount(b"proc", os.path.join(root, "proc"), b"proc", 0)
        mount(b"tmpfs", os.path.join(root, "tmp"), b"tmpfs", MS_NOSUID | MS_NODEV, b"size=32m")
        _bind_pyproj(root, request.get("pyproj_prefix"))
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
    if _LIBC.pivot_root(root.encode(), (root + "/put_old").encode()) != 0:
        fail("pivot_root")
    os.chdir("/")
    if _LIBC.umount2(b"/put_old", MNT_DETACH) != 0:
        fail("umount put_old")
    try:
        os.rmdir("/put_old")
    except OSError:
        fail("rmdir put_old")
    # The pinned files are in place. /tmp stays a separate tmpfs.
    try:
        mount(b"/", "/", None, MS_BIND | MS_REMOUNT | MS_RDONLY)
    except OSError as exc:
        fail(f"mount {exc.errno}")
    drop_privileges()
    environment = dict(_SCRUBBED)
    prefix = request.get("pyproj_prefix")
    if prefix:
        # python -I ignores PYTHONPATH. The worker inserts this prefix itself.
        environment["ODSP_PYPROJ_PREFIX"] = prefix
        environment["PROJ_NETWORK"] = "OFF"
        environment["PROJ_DATA"] = prefix + "/pyproj/proj_dir/share/proj"
    os.execve(
        binary,
        [binary, "-I", "-B", f"/app/{entry}"],
        environment,
    )
    fail("exec")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as exc:
        fail(type(exc).__name__)
