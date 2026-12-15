"""What is on a scanned page: ink mask, empty (white) pages and unwritten grid sheets.

Ink is measured relative to the paper (90th percentile of the raster), so
grey scans and slightly yellow paper behave like white ones; a border strip
(`tuning.MARGIN_FRACTION`) is ignored because scanners leave shadows and
punched holes there. All functions take analysis rasters (`page_raster`).
"""

from __future__ import annotations

import numpy as np

from app.infrastructure.imaging import tuning
from app.infrastructure.imaging.page_raster import box_blur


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


def _detail(raster: np.ndarray) -> np.ndarray:
    """Ink of the inner page against the *local* paper level (zero mean), so shadows and gradients do not count.

    Continuous, no threshold: faint grids that `ink_mask` misses still show
    up here, which keeps them from being taken for white pages.
    """
    height, width = raster.shape
    margin_y, margin_x = int(height * tuning.MARGIN_FRACTION), int(width * tuning.MARGIN_FRACTION)
    inner = raster[margin_y : height - margin_y, margin_x : width - margin_x].astype(np.float32)
    detail = np.clip(box_blur(inner, tuning.PAPER_BLUR_RADIUS) - inner, 0.0, None)
    return detail - detail.mean()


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


def periodic_share(raster: np.ndarray) -> float:
    """Share of the page's structure energy in its strongest frequencies (0..1).

    A printed grid (lines, squares, dots) is periodic: nearly all its energy
    sits in a few spectral peaks. Writing and printed text are broadband and
    pull the share down. Measured on `_detail`, so it works for faint grids.
    """
    detail = _detail(raster)
    if not detail.size:
        return 0.0
    power = np.abs(np.fft.rfft2(detail)) ** 2
    power[0, 0] = 0.0
    total = float(power.sum())
    if total <= 0.0:
        return 0.0
    count = max(1, int(power.size * tuning.GRID_PEAK_BINS_FRACTION))
    strongest = np.partition(power.ravel(), power.size - count)[power.size - count :]
    return float(strongest.sum()) / total


def is_empty_grid(raster: np.ndarray) -> bool:
    """True for a ruled, squared or dotted sheet without writing ("vermutlich leer"); expects a deskewed raster.

    Only a marker for the review - such pages are never deleted automatically
    (user decision 2026-12-15): faint pencil writing could be on them.
    """
    return not is_blank(raster) and periodic_share(raster) >= tuning.GRID_PERIODIC_SHARE
