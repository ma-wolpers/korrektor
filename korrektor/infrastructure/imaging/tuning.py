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
"""Deskew search range/steps and the point sample size of the projection profile."""

SKEW_CONTRAST = 8
"""Deskew points: pixels this many gray levels darker than their local paper (pale ruled lines: ~10-18, paper noise: ~2)."""

MATCH_MIN_SCORE = 0.35
"""Normalised correlation a page needs with a Grundseite to be assigned to it at all."""

MATCH_CONFIDENT_SCORE = 0.5
MATCH_CONFIDENT_MARGIN = 0.08
"""Below this score, or closer than this margin to the second best Grundseite, an assignment is "unsicher"."""

MATCH_SAME_PAGE_SCORE = 0.68
"""Without template: two scans this similar show the same page of the exam and may found a Grundseite.

Stricter than `MATCH_CONFIDENT_SCORE`, which only picks the best of *known*
Grundseiten. Synthetic scans (2026-12-25): same page 0.65-0.94 depending on
the amount of handwriting, different pages of one exam <= 0.64, written lined
paper <= 0.58, written squared paper <= 0.36.
"""

COMMON_PART_PAGES = 5
"""At most this many scans are laid on top of each other to get the print of a new Grundseite without the handwriting."""

MAX_SHIFT_FRACTION = 0.15
"""Largest shift searched when aligning, as a share of the page size (≈ 3 cm on A4)."""

PAPER_BLUR_RADIUS = 8
"""Radius (px, ≈ 4 mm) of the local paper level the content measures subtract (removes shadows/gradients)."""

BLANK_DETAIL_STD = 2.0
"""A white page also needs less structure than this (std of the local ink): faint grids stay above it."""

GRID_LINE_SPREAD_PX = 1
"""A full-length line may wander by this many pixels and still be removed before the writing test."""

GRID_WRITING_CONTRAST = 20
GRID_WRITING_FRACTION = 0.0015
"""A sheet is an unwritten grid if less than 0.15 % of it is darker than its paper by 20 levels once full-length lines are removed.

Real scans (2026-12-15): empty ruled sheets <= 0.05 %, one handwritten word ~0.3 %.
"""

MIN_ROTATION_DEG = 0.05
MIN_SHIFT_MM = 0.3
"""Smaller corrections are dropped: the page then stays an untouched 1:1 copy instead of being rebuilt."""
