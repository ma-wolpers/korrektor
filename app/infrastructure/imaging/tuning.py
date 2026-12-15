"""Tuning constants of the Scan-Werkstatt Auto-Korrektur - the one place for every threshold.

All raster measures refer to the analysis raster (`ANALYSIS_DPI`); lengths
given in mm are converted where they are used. Calibrated on the synthetic
scans of `tests/scan_fixtures.py` and checked against real (anonymous)
sample pages outside the repository.
"""

# line-limit: data-only
from __future__ import annotations

ANALYSIS_DPI = 50
"""Resolution of the analysis rasters (A4 ≈ 413×585 px): fast, and with sub-pixel peaks ~0.1 mm precise."""

SIGNATURE_FACTOR = 2
"""Matching signatures are the analysis raster reduced by this factor (block mean) and blurred."""

INK_DELTA = 50
"""A pixel counts as ink if it is this much darker than the paper (90th percentile of the page)."""

MARGIN_FRACTION = 0.04
"""Border strip ignored for ink measures (scanner shadows, punched holes, staples)."""

BLANK_INK_FRACTION = 0.0015
"""Below this share of ink pixels in the inner page the page is empty (white back side)."""

SKEW_MAX_DEG = 10.0
SKEW_COARSE_STEP_DEG = 0.25
SKEW_FINE_STEP_DEG = 0.02
SKEW_MAX_POINTS = 60000
"""Deskew search range/steps and the ink-point sample size of the projection profile."""

MATCH_MIN_SCORE = 0.35
"""Normalised correlation a page needs with a Grundseite to be assigned to it at all."""

MATCH_CONFIDENT_SCORE = 0.5
MATCH_CONFIDENT_MARGIN = 0.08
"""Below this score, or closer than this margin to the second best Grundseite, an assignment is "unsicher"."""

MAX_SHIFT_FRACTION = 0.15
"""Largest shift searched when aligning, as a share of the page size (≈ 3 cm on A4)."""

PAPER_BLUR_RADIUS = 8
"""Radius (px, ≈ 4 mm) of the local paper level the content measures subtract (removes shadows/gradients)."""

BLANK_DETAIL_STD = 2.0
"""A white page also needs less structure than this (std of the local ink): faint grids stay above it."""

GRID_PEAK_BINS_FRACTION = 0.002
GRID_PERIODIC_SHARE = 0.85
"""A sheet is an unwritten grid if its strongest 0.2 % of frequencies carry at least this share of its structure energy."""

MIN_ROTATION_DEG = 0.05
MIN_SHIFT_MM = 0.3
"""Smaller corrections are dropped: the page then stays an untouched 1:1 copy instead of being rebuilt."""
