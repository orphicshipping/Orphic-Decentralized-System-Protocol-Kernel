# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Strict north-up raster contracts for small reference workloads.

Adapted from the pilot src/net_geomatics/common.py. Rasters stay as nested
lists. None is nodata. NumPy is not imported.
"""

from __future__ import annotations

from copy import deepcopy
import math
from typing import Any

MAX_CELLS = 65536


def keys(value: Any, expected: set[str]) -> None:
    if type(value) is not dict or set(value) != set(expected):
        raise ValueError("Unexpected or missing fields; expected " + str(sorted(expected)))


def number(value: Any) -> float:
    if type(value) not in (int, float) or not math.isfinite(value) or abs(value) > 1e100:
        raise ValueError("Require finite bounded numeric values, not booleans")
    return float(value)


def text(value: Any) -> str:
    if type(value) is not str or not value.strip() or len(value) > 512:
        raise ValueError("Require bounded nonempty text")
    return value


def output_number(value: Any) -> float:
    if type(value) not in (int, float) or abs(value) > 1e150 or not math.isfinite(value):
        raise ValueError("Require a finite bounded output number, not a boolean")
    return float(value)


def raster(value: dict[str, Any]) -> list[list[float]]:
    keys(value, {"values", "crs", "transform", "unit"})
    text(value["crs"])
    text(value["unit"])
    transform = value["transform"]
    if type(transform) is not list or len(transform) != 6:
        raise ValueError("Transform must be [x_origin, dx, 0, y_origin, 0, dy]")
    transform = [number(item) for item in transform]
    if transform[1] <= 0 or transform[5] >= 0 or transform[2] != 0 or transform[4] != 0:
        raise ValueError("Require north-up grid: positive dx, negative dy, no rotation")
    rows = value["values"]
    if type(rows) is not list or not rows or type(rows[0]) is not list or not rows[0]:
        raise ValueError("Require nonempty rectangular raster")
    width = len(rows[0])
    if len(rows) * width > MAX_CELLS:
        raise ValueError("Raster exceeds 65536-cell bound")
    grid: list[list[float]] = []
    for row in rows:
        if type(row) is not list or len(row) != width:
            raise ValueError("Require rectangular raster")
        grid.append([math.nan if cell is None else number(cell) for cell in row])
    return grid


def aligned(*rasters: dict[str, Any]) -> list[list[list[float]]]:
    arrays = [raster(item) for item in rasters]
    for item, grid in zip(rasters, arrays):
        if len(grid) != len(arrays[0]) or len(grid[0]) != len(arrays[0][0]) or item["crs"] != rasters[0]["crs"] or item["transform"] != rasters[0]["transform"]:
            raise ValueError("Raster CRS, transform and shape must match exactly; reproject upstream")
    return arrays


def _finite(value: float) -> bool:
    return value == value and value not in (float("inf"), float("-inf"))


def output_raster(template: dict[str, Any], values: list[list[float]], unit: str | None = None) -> dict[str, Any]:
    result = deepcopy(template)
    encoded = []
    for row in values:
        encoded.append([None if not _finite(cell) else float(cell) for cell in row])
        if any(cell in (float("inf"), float("-inf")) for cell in row):
            raise ValueError("Numerical overflow in raster result")
    result["values"] = encoded
    if unit is not None:
        result["unit"] = unit
    return result


def example_raster(values: list[list[Any]], unit: str = "1") -> dict[str, Any]:
    return {
        "values": values,
        "crs": "LOCAL_METRE:synthetic-campus",
        "transform": [0, 10, 0, 30, 0, -10],
        "unit": unit,
    }
