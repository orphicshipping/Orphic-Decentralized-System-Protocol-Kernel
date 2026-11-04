# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""PLY vertex reader.

Adapted from instruments/domain/bim-estimator/gat/geometry/scan_io.py in the
pilot. ASCII 1.0 and binary little-endian 1.0 are accepted. List-valued vertex
properties are refused. The reader takes bytes, never a model-supplied path.
NumPy is not used.
"""

from __future__ import annotations

import struct


class PlyRejected(ValueError):
    pass


_SCALAR = {
    "char": "b",
    "int8": "b",
    "uchar": "B",
    "uint8": "B",
    "short": "h",
    "int16": "h",
    "ushort": "H",
    "uint16": "H",
    "int": "i",
    "int32": "i",
    "uint": "I",
    "uint32": "I",
    "float": "f",
    "float32": "f",
    "double": "d",
    "float64": "d",
}


def load_ply_bytes(raw: bytes) -> list[list[float]]:
    if not isinstance(raw, (bytes, bytearray)) or not raw.startswith(b"ply"):
        raise PlyRejected("not a PLY")
    if raw.startswith(b"ply\nformat binary_little_endian 1.0") or b"format binary_little_endian 1.0" in raw.split(b"end_header", 1)[0]:
        return _load_binary(bytes(raw))
    return load_ply_ascii(raw.decode("ascii"))


def load_ply_ascii(text: str) -> list[list[float]]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "ply":
        raise PlyRejected("not a PLY")
    if "format ascii 1.0" not in {line.strip() for line in lines}:
        raise PlyRejected("only ASCII 1.0 is accepted")
    count = None
    properties: list[str] = []
    in_vertex = False
    header_end = None
    for index, line in enumerate(lines):
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "element" and len(parts) >= 3 and parts[1] == "vertex":
            count = int(parts[2])
            in_vertex = True
            properties = []
            continue
        if parts[0] == "element" and in_vertex:
            in_vertex = False
        if in_vertex and parts[0] == "property":
            if parts[1] == "list":
                raise PlyRejected("vertex list properties are refused")
            properties.append(parts[-1])
        if parts[0] == "end_header":
            header_end = index + 1
            break
    if count is None or header_end is None or properties[:3] != ["x", "y", "z"]:
        raise PlyRejected("vertex header must start with x y z")
    body = [line for line in lines[header_end:] if line.strip()]
    if len(body) < count:
        raise PlyRejected("truncated vertex list")
    points = []
    for line in body[:count]:
        values = line.split()
        if len(values) < 3:
            raise PlyRejected("short vertex")
        point = [float(values[0]), float(values[1]), float(values[2])]
        if any(item != item or item in (float("inf"), float("-inf")) for item in point):
            raise PlyRejected("non-finite vertex")
        points.append(point)
    return points


def _load_binary(raw: bytes) -> list[list[float]]:
    marker = b"end_header\n"
    end = raw.find(marker)
    if end < 0:
        raise PlyRejected("missing end_header")
    header = raw[:end].decode("ascii")
    body = raw[end + len(marker) :]
    count = None
    properties: list[tuple[str, str]] = []
    in_vertex = False
    for line in header.splitlines():
        parts = line.split()
        if not parts or parts[0] in {"comment", "obj_info", "ply", "format"}:
            continue
        if parts[0] == "element" and len(parts) == 3:
            in_vertex = parts[1] == "vertex"
            if in_vertex:
                if count is not None:
                    raise PlyRejected("vertex element must be first")
                count = int(parts[2])
            continue
        if in_vertex and parts[0] == "property":
            if len(parts) >= 2 and parts[1] == "list":
                raise PlyRejected("vertex list properties are refused")
            if len(parts) != 3 or parts[1] not in _SCALAR:
                raise PlyRejected("unsupported vertex property")
            properties.append((parts[2], parts[1]))
    if count is None or not properties:
        raise PlyRejected("vertex header must include x y z")
    names = [name for name, _ in properties]
    if not {"x", "y", "z"} <= set(names):
        raise PlyRejected("vertex element lacks x y z")
    layout = "<" + "".join(_SCALAR[kind] for _, kind in properties)
    width = struct.calcsize(layout)
    if len(body) < count * width:
        raise PlyRejected("truncated binary vertices")
    points = []
    for index in range(count):
        values = struct.unpack_from(layout, body, index * width)
        point = [float(values[names.index(axis)]) for axis in "xyz"]
        if any(item != item or item in (float("inf"), float("-inf")) for item in point):
            raise PlyRejected("non-finite vertex")
        points.append(point)
    return points
