# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""In-process drift estimate. A slope is not a calibration and not evidence.

The series must already be retained. This instrument does not read a device.
"""

from __future__ import annotations

import math
from typing import Any

INSTRUMENT_ID = "physical.drift_estimate@1.0.0"
AUTHORITY = {"calibration": "not_established", "actuation": "not_permitted", "admitted_as_evidence": False}


def estimate(samples: list[dict[str, Any]]) -> dict[str, Any]:
    if not isinstance(samples, list) or len(samples) < 2:
        raise ValueError("drift needs at least two samples")
    times = []
    values = []
    for sample in samples:
        if set(sample) != {"t", "v"}:
            raise ValueError("each sample is t and v")
        t = float(sample["t"])
        v = float(sample["v"])
        if not math.isfinite(t) or not math.isfinite(v):
            raise ValueError("drift samples must be finite")
        times.append(t)
        values.append(v)
    if any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("drift times must increase")
    mean_t = sum(times) / len(times)
    mean_v = sum(values) / len(values)
    denom = sum((t - mean_t) ** 2 for t in times)
    if denom == 0:
        raise ValueError("drift times are degenerate")
    slope = sum((t - mean_t) * (v - mean_v) for t, v in zip(times, values)) / denom
    return {
        "schema": "odsp.drift_estimate.v1",
        "instrument_id": INSTRUMENT_ID,
        "slope_per_second": slope,
        "sample_count": len(samples),
        "authority": dict(AUTHORITY),
    }
