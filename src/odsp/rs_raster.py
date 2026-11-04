# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""NDVI on a declared integer window.

The counts, scale, offset, nodata and keep-codes are the synthetic scene in
Notations-FrameMapper-RunTime tools/ciw-rs/fixture.py at
056dd42cce3131d772273aa41ad232e79ac3e729. The ratio is the worker formula
(scaled_nir - scaled_red) / (scaled_nir + scaled_red). GeoTIFF bytes are not
opened here.
"""

from __future__ import annotations

import math
from typing import Any

REPOSITORY = "orphicsystems/Notations-FrameMapper-RunTime"
REVISION = "056dd42cce3131d772273aa41ad232e79ac3e729"
PREVIOUS_REPOSITORY = "giasonpooni/Geospatial-Systems-Compiler"
FORMULA = "(scaled_nir-scaled_red)/(scaled_nir+scaled_red)"


def index_window(
    red: list[list[int]],
    nir: list[list[int]],
    quality: list[list[int]] | None,
    *,
    scale: float,
    offset: float,
    nodata: int,
    keep_codes: tuple[int, ...] | None,
) -> dict[str, Any]:
    height = len(red)
    width = len(red[0]) if height else 0
    if height == 0 or any(len(row) != width for row in red) or len(nir) != height or any(len(row) != width for row in nir):
        raise ValueError("red and nir windows must share a shape")
    if quality is not None and (len(quality) != height or any(len(row) != width for row in quality)):
        raise ValueError("quality window must share the band shape")
    values: list[float | None] = []
    counts = {"nodata": 0, "quality_mask": 0, "nonfinite_input": 0, "zero_denominator": 0, "nonfinite_result": 0}
    finite: list[float] = []
    for row in range(height):
        for column in range(width):
            red_dn = red[row][column]
            nir_dn = nir[row][column]
            if red_dn == nodata or nir_dn == nodata:
                counts["nodata"] += 1
                values.append(None)
                continue
            if keep_codes is not None and (quality is None or quality[row][column] not in keep_codes):
                counts["quality_mask"] += 1
                values.append(None)
                continue
            red_value = red_dn * scale + offset
            nir_value = nir_dn * scale + offset
            if not math.isfinite(red_value) or not math.isfinite(nir_value):
                counts["nonfinite_input"] += 1
                values.append(None)
                continue
            denominator = nir_value + red_value
            if denominator == 0:
                counts["zero_denominator"] += 1
                values.append(None)
                continue
            index = (nir_value - red_value) / denominator
            if not math.isfinite(index) or abs(index) > 1e100:
                counts["nonfinite_result"] += 1
                values.append(None)
                continue
            finite.append(index)
            values.append(index)
    return {
        "repository": REPOSITORY,
        "revision": REVISION,
        "formula": FORMULA,
        "quantity": "ndvi",
        "shape": [height, width],
        "order": "row_major",
        "values": values,
        "valid_count": len(finite),
        "total_count": height * width,
        "excluded_counts": counts,
        "mean": (sum(finite) / len(finite)) if finite else None,
        "clamped": False,
        "executed_worker": True,
        "cog_io": "not_executed",
        "authorizes_admission": False,
    }


def synthetic_qualification_scene(*, offset: float = 0.0, keep_codes: tuple[int, ...] | None = (4, 5, 6)) -> dict[str, Any]:
    """The 4 by 4 counts written by tools/ciw-rs/fixture.py."""
    red = [[1000, 1000, 1000, 1000] for _ in range(4)]
    nir = [[3000, 3000, 3000, 3000] for _ in range(4)]
    red[0] = [1000, 1000, 0, -9999]
    nir[0] = [3000, 1000, 0, 3000]
    quality = [[4, 4, 4, 4], [9, 4, 4, 4], [4, 4, 4, 4], [4, 4, 4, 4]]
    return index_window(red, nir, quality, scale=0.0001, offset=offset, nodata=-9999, keep_codes=keep_codes)
