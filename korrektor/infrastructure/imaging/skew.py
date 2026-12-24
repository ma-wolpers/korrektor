"""Deskew: the small rotation that makes the lines of a scanned page straight.

Projection profile of the ink: rotate the coordinates of the ink pixels by a
candidate angle and count them per row and per column. When the angle is
right, ruled lines, squares, dot rows and text lines fall into few rows and
columns, so the sum of squared counts peaks. Works for Schreiblinien,
Karopapier, Punktraster and plain text alike; horizontal and vertical
structures both count, so a page with mostly vertical lines works too.

The result is the *correction* in the Scan-Werkstatt convention: degrees
clockwise (`PageEdit.rotation_deg`), within ±`tuning.SKEW_MAX_DEG`. Quarter
turns (upside down, landscape) are not decided here - a grid looks the same
after 90° - but by comparing with the Grundseite (`registration`).
"""

from __future__ import annotations

import math

import numpy as np

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import local_contrast


def _profile_sharpness(x: np.ndarray, y: np.ndarray, degrees: float) -> float:
    """Sum of squared row and column counts after turning the points ``degrees`` clockwise (y down).

    Counts are split linearly between the two neighbouring bins, so the
    measure changes smoothly with the angle and the parabola refinement in
    `estimate_skew` can go below the bin size.
    """
    rad = math.radians(degrees)
    cos, sin = math.cos(rad), math.sin(rad)
    total = 0.0
    for coordinate in (x * sin + y * cos, x * cos - y * sin):
        shifted = coordinate - coordinate.min()
        lower = np.floor(shifted)
        upper_weight = shifted - lower
        index = lower.astype(np.int64)
        size = int(index.max()) + 2
        counts = np.bincount(index, weights=1.0 - upper_weight, minlength=size) + np.bincount(index + 1, weights=upper_weight, minlength=size)
        total += float(np.dot(counts, counts))
    return total


def _best_angle(x: np.ndarray, y: np.ndarray, angles: np.ndarray) -> tuple[float, int, list[float]]:
    """The sharpest of ``angles`` with its index and all scores."""
    scores = [_profile_sharpness(x, y, float(angle)) for angle in angles]
    best = int(np.argmax(scores))
    return float(angles[best]), best, scores


def estimate_skew(raster: np.ndarray) -> float:
    """Correction angle in degrees clockwise that straightens the page's lines (0.0 if there is too little ink).

    Coarse search over ±`SKEW_MAX_DEG`, fine search around the best coarse
    angle, then a parabola through the best fine angle and its neighbours.
    At most `SKEW_MAX_POINTS` points are used (evenly sampled).

    Points are pixels darker than their *local* paper by `SKEW_CONTRAST`
    (`local_contrast`), not `ink_mask`: on a pale ruled sheet the lines stay
    above the global ink threshold and the page would not be straightened
    (real scan 2026-12-15); dark scan borders do not count either.
    """
    contrast = local_contrast(raster)
    ys, xs = np.nonzero(contrast > tuning.SKEW_CONTRAST)
    if xs.size < 50:
        return 0.0
    if xs.size > tuning.SKEW_MAX_POINTS:
        keep = np.linspace(0, xs.size - 1, tuning.SKEW_MAX_POINTS).astype(np.int64)
        xs, ys = xs[keep], ys[keep]
    height, width = contrast.shape
    x = xs.astype(np.float64) - width / 2
    y = ys.astype(np.float64) - height / 2
    coarse = np.arange(-tuning.SKEW_MAX_DEG, tuning.SKEW_MAX_DEG + 1e-9, tuning.SKEW_COARSE_STEP_DEG)
    center, _, _ = _best_angle(x, y, coarse)
    step = tuning.SKEW_FINE_STEP_DEG
    fine = center + np.arange(-tuning.SKEW_COARSE_STEP_DEG, tuning.SKEW_COARSE_STEP_DEG + 1e-9, step)
    angle, index, scores = _best_angle(x, y, fine)
    if 0 < index < len(scores) - 1:
        left, middle, right = scores[index - 1], scores[index], scores[index + 1]
        curvature = left - 2 * middle + right
        if curvature < 0:
            angle += step * 0.5 * (left - right) / curvature
    return round(angle, 3)
