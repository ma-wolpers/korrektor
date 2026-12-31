"""What is on a scanned page: ink mask, empty (white) pages and unwritten grid sheets.

Ink is measured relative to the paper (90th percentile of the raster), so
grey scans and slightly yellow paper behave like white ones; a border strip
(`tuning.MARGIN_FRACTION`) is ignored because scanners leave shadows and
punched holes there. All functions take analysis rasters (`page_raster`).
"""

from __future__ import annotations

import numpy as np

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_raster import box_blur


def ink_mask(raster: np.ndarray) -> np.ndarray:
    """Boolean mask of ink pixels (clearly darker than the paper); the border strip is always ``False``."""
    paper = float(np.percentile(raster, 90))
    mask = raster < paper - tuning.INK_DELTA
    height, width = raster.shape
    margin_y, margin_x = int(height * tuning.MARGIN_FRACTION), int(width * tuning.MARGIN_FRACTION)
    mask[:margin_y, :] = False
    mask[height - margin_y :, :] = False
    mask[:, :margin_x] = False
    mask[:, width - margin_x :] = False
    return mask


def _inner(mask: np.ndarray) -> np.ndarray:
    """The mask without its border strip (the part `ink_mask` measures)."""
    height, width = mask.shape
    margin_y, margin_x = int(height * tuning.MARGIN_FRACTION), int(width * tuning.MARGIN_FRACTION)
    return mask[margin_y : height - margin_y, margin_x : width - margin_x]


def ink_fraction(raster: np.ndarray) -> float:
    """Share of ink pixels in the inner page (0..1)."""
    inner = _inner(ink_mask(raster))
    return float(inner.mean()) if inner.size else 0.0


def local_contrast(raster: np.ndarray) -> np.ndarray:
    """How much darker each pixel of the inner page is than the paper *around* it (gray levels, >= 0).

    The local paper level is a box blur, so shadows, gradients and grey
    scans do not count, while faint lines that `ink_mask` misses (a pale
    ruled sheet stays above its global threshold) still stand out. Basis of
    the white-page test, the deskew points and the writing test.
    """
    height, width = raster.shape
    margin_y, margin_x = int(height * tuning.MARGIN_FRACTION), int(width * tuning.MARGIN_FRACTION)
    return _contrast(raster[margin_y : height - margin_y, margin_x : width - margin_x])


def _contrast(part: np.ndarray) -> np.ndarray:
    """How much darker each pixel is than the paper around it (see `local_contrast`), for any part of a page."""
    part = part.astype(np.float32)
    return np.clip(box_blur(part, tuning.PAPER_BLUR_RADIUS) - part, 0.0, None)


def _detail(raster: np.ndarray) -> np.ndarray:
    """`local_contrast` with zero mean: its spread says whether there is any structure at all."""
    contrast = local_contrast(raster)
    return contrast - contrast.mean() if contrast.size else contrast


def is_blank(raster: np.ndarray) -> bool:
    """True for a practically white page (empty back side, blank sheet).

    Both must hold: almost no ink pixels (`BLANK_INK_FRACTION`) *and* almost
    no structure at all (`BLANK_DETAIL_STD`) - a faint ruled or squared sheet
    has no ink pixels but clear structure and must never be deleted as white.
    """
    if ink_fraction(raster) >= tuning.BLANK_INK_FRACTION:
        return False
    detail = _detail(raster)
    return not detail.size or float(detail.std()) < tuning.BLANK_DETAIL_STD


def _line_profile(contrast: np.ndarray, axis: int) -> np.ndarray:
    """Contrast of the lines that run through whole rows (``axis`` 1) or columns (0), shaped to be laid over ``contrast``.

    The median of a row is the line where a line crosses the whole row and
    paper elsewhere; it is widened by ±`GRID_LINE_SPREAD_PX` rows so a line
    that wanders by a pixel (residual skew, scanner) is found too.
    """
    spread = tuning.GRID_LINE_SPREAD_PX
    profile = np.median(contrast, axis=axis)
    profile = np.max(np.stack([np.roll(profile, shift) for shift in range(-spread, spread + 1)]), axis=0)
    return profile[:, None] if axis == 1 else profile[None, :]


def _without_lines(contrast: np.ndarray) -> np.ndarray:
    """`local_contrast` minus ruled and squared lines (`_line_profile` of rows, then columns). Writing, text and boxes stay."""
    for axis in (1, 0):
        contrast = np.clip(contrast - _line_profile(contrast, axis), 0.0, None)
    return contrast


def content_contrast(raster: np.ndarray) -> np.ndarray:
    """`local_contrast` of writing, print and drawings only: ruled and squared lines are taken out. Expects a deskewed raster."""
    return _without_lines(local_contrast(raster))


def ink_off_lines(raster: np.ndarray, contrast: float) -> np.ndarray:
    """Pixels of the whole raster, border strip included, darker than their paper by ``contrast`` and on no full-length line.

    For finding out how far writing reaches (`ink_guard`). A row or column with a line
    is left out as a whole: towards the end of the sheet a line stands
    out more than in the middle, so subtracting it as in `content_mask` would leave
    its ends. Writing is higher than a line and stays visible beside it.
    """
    levels = _contrast(raster)
    line_level = contrast / 4
    return (levels > contrast) & (_line_profile(levels, 1) < line_level) & (_line_profile(levels, 0) < line_level)


def content_mask(raster: np.ndarray, contrast: float) -> np.ndarray:
    """Pixels of the inner page darker than their paper by ``contrast`` levels, without full-length lines.

    What is left is writing, print and drawings: basis of the unwritten-sheet
    test, the print check (`print_check`) and the writing direction
    (`writing_direction`). Expects a deskewed raster.
    """
    return content_contrast(raster) > contrast


def writing_fraction(raster: np.ndarray) -> float:
    """Share of the inner page that is clearly darker than its paper *and* not part of a full-length line (0..1).

    Calibrated on real scans (2026-12-15): empty ruled sheets 0.00002-0.0005,
    a single handwritten word on them ~0.003, exam pages ~0.06. A spectral
    "is it periodic?" test failed there - handwriting on ruled paper follows
    the lines and is periodic itself.
    """
    mask = content_mask(raster, tuning.GRID_WRITING_CONTRAST)
    return float(mask.mean()) if mask.size else 0.0


def is_empty_grid(raster: np.ndarray) -> bool:
    """True for a ruled or squared sheet without writing ("vermutlich leer"); expects a deskewed raster.

    Only a marker for the review - such pages are never deleted automatically
    (user decision 2026-12-15): faint pencil writing could be on them.
    GRENZE: dotted sheets keep their dots in `_without_lines` and are not marked.
    """
    return not is_blank(raster) and writing_fraction(raster) < tuning.GRID_WRITING_FRACTION
