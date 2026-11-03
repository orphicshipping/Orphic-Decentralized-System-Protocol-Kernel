# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""ASCII PLY vertex reader.

Adapted from the shape of instruments/domain/bim-estimator/gat/geometry/scan_io.py
in the pilot. Only ASCII 1.0 with x, y, z as the first three vertex properties
is accepted. Binary PLY and paths from the model are not accepted. NumPy is
not used.
"""

from __future__ import annotations


class PlyRejected(ValueError):
    pass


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
