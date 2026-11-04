# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aligned raster calculations from the pilot src/net_geomatics/earth_observation.py.

These operators do not fetch imagery, infer band identity, or reproject.
None is the only nodata mark. Named indices are the same normalized difference
with the conventional band order: NDVI, NDWI, NDBI, and NBR.
"""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any

from odsp.net_geomatics.common import aligned, example_raster, keys, number, output_raster, raster, text

NAMED_INDICES = {
    "ndvi": ("near_infrared", "red"),
    "ndwi": ("green", "near_infrared"),
    "ndbi": ("swir", "near_infrared"),
    "nbr": ("near_infrared", "swir"),
}


def _same_unit(*rasters: dict[str, Any]) -> None:
    if any(item["unit"] != rasters[0]["unit"] for item in rasters[1:]):
        raise ValueError("Raster units must match exactly; convert upstream")


def _integer(value: Any, minimum: int, maximum: int, name: str) -> int:
    if type(value) is not int or not minimum <= value <= maximum:
        raise ValueError(f"{name} must be an integer from {minimum} to {maximum}")
    return value


def _finite(value: float) -> bool:
    return value == value and value not in (float("inf"), float("-inf"))


def normalized_difference(parameters: dict[str, Any]) -> dict[str, Any]:
    keys(parameters, {"a", "b", "a_band", "b_band"})
    a_name, b_name = text(parameters["a_band"]), text(parameters["b_band"])
    if a_name == b_name:
        raise ValueError("Declare distinct spectral band labels")
    a_grid, b_grid = aligned(parameters["a"], parameters["b"])
    _same_unit(parameters["a"], parameters["b"])
    values: list[list[float]] = []
    valid = zero = 0
    for a_row, b_row in zip(a_grid, b_grid):
        out = []
        for a_cell, b_cell in zip(a_row, b_row):
            denominator = a_cell + b_cell
            if _finite(a_cell) and _finite(b_cell) and denominator != 0:
                out.append((a_cell - b_cell) / denominator)
                valid += 1
            else:
                out.append(math.nan)
                if _finite(denominator) and denominator == 0:
                    zero += 1
        values.append(out)
    return {
        "raster": output_raster(parameters["a"], values, "1"),
        "definition": "(a-b)/(a+b)",
        "bands": {"a": a_name, "b": b_name},
        "valid_cell_count": valid,
        "zero_denominator_count": zero,
        "interpretation": "Band labels are operator declarations; values are not clipped or sensor-validated.",
    }


def named_index(name: str, a_raster: dict[str, Any], b_raster: dict[str, Any]) -> dict[str, Any]:
    if name not in NAMED_INDICES:
        raise ValueError("Unknown band index")
    a_band, b_band = NAMED_INDICES[name]
    result = normalized_difference({"a": a_raster, "b": b_raster, "a_band": a_band, "b_band": b_band})
    result["index"] = name
    return result


def savi(nir: dict[str, Any], red: dict[str, Any], soil_line: float = 0.5) -> dict[str, Any]:
    """Soil-adjusted vegetation index. L is an explicit operator constant."""
    length = number(soil_line)
    if not 0 < length <= 1:
        raise ValueError("SAVI soil line L must lie in (0, 1]")
    keys_nir, keys_red = aligned(nir, red)
    _same_unit(nir, red)
    values: list[list[float]] = []
    for n_row, r_row in zip(keys_nir, keys_red):
        row = []
        for n_cell, r_cell in zip(n_row, r_row):
            denominator = n_cell + r_cell + length
            if _finite(n_cell) and _finite(r_cell) and denominator != 0:
                row.append((1 + length) * (n_cell - r_cell) / denominator)
            else:
                row.append(math.nan)
        values.append(row)
    return {"raster": output_raster(nir, values, "1"), "definition": "(1+L)*(nir-red)/(nir+red+L)", "L": length, "index": "savi"}


def evi(nir: dict[str, Any], red: dict[str, Any], blue: dict[str, Any]) -> dict[str, Any]:
    """Enhanced vegetation index with the published G=2.5, C1=6, C2=7.5, L=1 coefficients."""
    grids = aligned(nir, red, blue)
    _same_unit(nir, red, blue)
    values: list[list[float]] = []
    for n_row, r_row, b_row in zip(*grids):
        row = []
        for n_cell, r_cell, b_cell in zip(n_row, r_row, b_row):
            denominator = n_cell + 6 * r_cell - 7.5 * b_cell + 1
            if _finite(n_cell) and _finite(r_cell) and _finite(b_cell) and denominator != 0:
                row.append(2.5 * (n_cell - r_cell) / denominator)
            else:
                row.append(math.nan)
        values.append(row)
    return {
        "raster": output_raster(nir, values, "1"),
        "definition": "2.5*(nir-red)/(nir+6*red-7.5*blue+1)",
        "index": "evi",
    }


def _acquisition_time(value: Any) -> datetime:
    text(value)
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("Acquisition time must be ISO 8601 with timezone") from exc
    if result.tzinfo is None or result.utcoffset() is None:
        raise ValueError("Acquisition time must include a timezone")
    return result


def change(parameters: dict[str, Any]) -> dict[str, Any]:
    keys(parameters, {"before", "after", "before_time", "after_time", "quantity"})
    quantity = text(parameters["quantity"])
    before_time = _acquisition_time(parameters["before_time"])
    after_time = _acquisition_time(parameters["after_time"])
    if after_time <= before_time:
        raise ValueError("after_time must be later than before_time")
    before, after = aligned(parameters["before"], parameters["after"])
    _same_unit(parameters["before"], parameters["after"])
    values = [[a - b for a, b in zip(a_row, b_row)] for a_row, b_row in zip(after, before)]
    valid = sum(_finite(cell) for row in values for cell in row)
    return {
        "raster": output_raster(parameters["before"], values),
        "definition": "after-before",
        "quantity": quantity,
        "before_time": parameters["before_time"],
        "after_time": parameters["after_time"],
        "elapsed_seconds": (after_time - before_time).total_seconds(),
        "valid_cell_count": valid,
        "interpretation": "Arithmetic change only; registration and sensor comparability are not verified.",
    }


def radiometry(parameters: dict[str, Any]) -> dict[str, Any]:
    """Thermal or reflectance affine conversion. Coefficients are operator supplied."""
    keys(parameters, {"raster", "scale", "offset", "output_unit", "coefficient_source"})
    data = raster(parameters["raster"])
    scale, offset = number(parameters["scale"]), number(parameters["offset"])
    values = [[scale * cell + offset if _finite(cell) else math.nan for cell in row] for row in data]
    return {
        "raster": output_raster(parameters["raster"], values, text(parameters["output_unit"])),
        "definition": "output=scale*input+offset",
        "scale": scale,
        "offset": offset,
        "coefficient_source": text(parameters["coefficient_source"]),
        "interpretation": "Coefficients are operator supplied; calibration validity is not verified.",
    }


def classify(parameters: dict[str, Any]) -> dict[str, Any]:
    keys(parameters, {"bands", "prototypes"})
    bands = parameters["bands"]
    if type(bands) is not list or not 1 <= len(bands) <= 32:
        raise ValueError("Require 1 to 32 named bands")
    names = []
    for band in bands:
        keys(band, {"name", "raster"})
        names.append(text(band["name"]))
    if len(set(names)) != len(names):
        raise ValueError("Band names must be unique")
    rasters = [band["raster"] for band in bands]
    arrays = aligned(*rasters)
    _same_unit(*rasters)
    centroids = []
    classes = []
    for prototype in parameters["prototypes"]:
        keys(prototype, {"class_id", "label", "values"})
        classes.append({"class_id": _integer(prototype["class_id"], 0, 2147483647, "class_id"), "label": text(prototype["label"])})
        if type(prototype["values"]) is not list or len(prototype["values"]) != len(bands):
            raise ValueError("Each prototype must provide one numeric value per band")
        centroids.append([number(value) for value in prototype["values"]])
    height, width = len(arrays[0]), len(arrays[0][0])
    labels: list[list[float]] = []
    distances: list[list[float]] = []
    valid = 0
    for row in range(height):
        label_row: list[float] = []
        distance_row: list[float] = []
        for col in range(width):
            sample = [arrays[band][row][col] for band in range(len(arrays))]
            if not all(_finite(value) for value in sample):
                label_row.append(math.nan)
                distance_row.append(math.nan)
                continue
            best_distance = math.inf
            best_id = math.nan
            for class_row, centroid in zip(classes, centroids):
                distance = math.sqrt(sum((sample[i] - centroid[i]) ** 2 for i in range(len(sample))))
                if distance < best_distance:
                    best_distance = distance
                    best_id = class_row["class_id"]
            label_row.append(float(best_id))
            distance_row.append(best_distance)
            valid += 1
        labels.append(label_row)
        distances.append(distance_row)
    return {
        "raster": output_raster(rasters[0], labels, "class_id"),
        "distance_raster": output_raster(rasters[0], distances, rasters[0]["unit"]),
        "classes": classes,
        "band_order": names,
        "tie_rule": "First prototype in supplied order",
        "valid_cell_count": valid,
        "interpretation": "Operator-supplied prototypes; no model fitting.",
    }


def focal(parameters: dict[str, Any]) -> dict[str, Any]:
    keys(parameters, {"raster", "window_size", "statistic"})
    data = raster(parameters["raster"])
    window = _integer(parameters["window_size"], 1, 31, "window_size")
    if window % 2 != 1 or parameters["statistic"] not in ("mean", "std"):
        raise ValueError("window_size must be odd and statistic must be mean or std")
    height, width = len(data), len(data[0])
    radius = window // 2
    values: list[list[float]] = []
    counts: list[list[float]] = []
    for row in range(height):
        value_row: list[float] = []
        count_row: list[float] = []
        for col in range(width):
            if not _finite(data[row][col]):
                value_row.append(math.nan)
                count_row.append(math.nan)
                continue
            samples = []
            for y in range(max(0, row - radius), min(height, row + radius + 1)):
                for x in range(max(0, col - radius), min(width, col + radius + 1)):
                    if _finite(data[y][x]):
                        samples.append(data[y][x])
            count = len(samples)
            mean = sum(samples) / count
            if parameters["statistic"] == "mean":
                value_row.append(mean)
            else:
                value_row.append(math.sqrt(sum((sample - mean) ** 2 for sample in samples) / count))
            count_row.append(float(count))
        values.append(value_row)
        counts.append(count_row)
    return {
        "raster": output_raster(parameters["raster"], values),
        "sample_count_raster": output_raster(parameters["raster"], counts, "count"),
        "window_size": window,
        "statistic": parameters["statistic"],
        "standard_deviation_ddof": 0 if parameters["statistic"] == "std" else None,
        "edge_rule": "Clip window at raster bounds; no padding or wrapping",
    }


OPERATIONS = {
    "geomatics.image.normalized-difference.v1": normalized_difference,
    "geomatics.image.change.v1": change,
    "geomatics.image.classify.v1": classify,
    "geomatics.image.focal.v1": focal,
    "geomatics.image.radiometry.v1": radiometry,
}
EXAMPLES = {"geomatics.image.radiometry.v1": {"scale": 0.0001, "offset": 0}}


def example_index() -> dict[str, Any]:
    return normalized_difference(
        {
            "a": example_raster([[0.8, 0.2], [0.4, None]], "reflectance"),
            "b": example_raster([[0.2, 0.2], [0.1, 0.3]], "reflectance"),
            "a_band": "near_infrared",
            "b_band": "red",
        }
    )
