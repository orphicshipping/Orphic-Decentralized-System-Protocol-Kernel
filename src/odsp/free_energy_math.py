# Copyright (C) 2026 Orphic Systems
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gaussian conditioning reference for a two-state, one-observation problem.

Adapted from the pilot free_energy_math.gaussian_reference Joseph update.
The information-form solver is not imported. NumPy is not used.
"""

from __future__ import annotations

import math
from typing import Any

LOG_2PI = math.log(2.0 * math.pi)


def gaussian_reference(
    *,
    prior_mean: list[float],
    prior_covariance: list[list[float]],
    observation: float,
    observation_row: list[float],
    observation_variance: float,
) -> dict[str, Any]:
    if len(prior_mean) != 2 or len(observation_row) != 2:
        raise ValueError("This reference is the two-state one-observation case")
    c00, c01 = prior_covariance[0]
    c10, c11 = prior_covariance[1]
    if c01 != c10:
        raise ValueError("prior covariance must be symmetric")
    g0, g1 = observation_row
    # s = sigma + g C g^T
    innovation_variance = observation_variance + g0 * (c00 * g0 + c01 * g1) + g1 * (c10 * g0 + c11 * g1)
    if innovation_variance <= 0:
        raise ValueError("innovation variance must be positive")
    # gain = C g^T / s
    cg0 = c00 * g0 + c01 * g1
    cg1 = c10 * g0 + c11 * g1
    gain = [cg0 / innovation_variance, cg1 / innovation_variance]
    innovation = observation - (g0 * prior_mean[0] + g1 * prior_mean[1])
    mean = [prior_mean[0] + gain[0] * innovation, prior_mean[1] + gain[1] * innovation]
    # Joseph: (I-KH) C (I-KH)^T + K sigma K^T
    a00, a01 = 1 - gain[0] * g0, -gain[0] * g1
    a10, a11 = -gain[1] * g0, 1 - gain[1] * g1
    # M = A C
    m00 = a00 * c00 + a01 * c10
    m01 = a00 * c01 + a01 * c11
    m10 = a10 * c00 + a11 * c10
    m11 = a10 * c01 + a11 * c11
    # A C A^T
    p00 = m00 * a00 + m01 * a01
    p01 = m00 * a10 + m01 * a11
    p10 = m10 * a00 + m11 * a01
    p11 = m10 * a10 + m11 * a11
    ksig = observation_variance
    covariance = [
        [p00 + gain[0] * ksig * gain[0], p01 + gain[0] * ksig * gain[1]],
        [p10 + gain[1] * ksig * gain[0], p11 + gain[1] * ksig * gain[1]],
    ]
    normalization = 0.5 * (LOG_2PI + math.log(innovation_variance))
    quadratic = innovation * innovation / innovation_variance
    return {
        "method": "observation_space_conditioning",
        "covariance_method": "joseph_conditional_covariance",
        "mean": mean,
        "covariance": covariance,
        "innovation": innovation,
        "log_evidence": -normalization - 0.5 * quadratic,
        "native_provider_qualified": False,
    }
