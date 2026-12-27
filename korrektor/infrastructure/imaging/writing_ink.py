"""The handwriting of a page without its squares or ruled lines, on a straightened page.

Squared paper is the first hurdle for finding task marks: with dark squares
all writing hangs together. `page_content.content_mask` removes only lines that
cross the *whole* page and works at 50 dpi - enough to tell whether a sheet is
written on, too coarse to read single characters.

Here every pixel is compared with what *runs on* to both sides of it: a ruled
line continues for centimetres, a stroke of writing ends after a few
millimetres. The level that runs on is a low rank of samples along the row
(and along the column): seven of nine must reach it. A plain median needs only
five, and dense writing with a thick pen reaches that itself and gets eaten
away; the two spare samples let a line fade or end.

Colour is used through one channel only, the darkest per pixel: every pen is
dark in at least one of red, green and blue.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from korrektor.core.domain.page_geometry import PageTransform
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_raster import transform_raster
from korrektor.infrastructure.imaging.skew import estimate_skew

_POINTS_PER_INCH = 72.0
MARK_SCALE = tuning.MARK_DPI / _POINTS_PER_INCH
"""Pixels per PDF point of the ink raster."""

_SORT_OF_NINE = (
    (0, 3), (1, 7), (2, 5), (4, 8), (0, 7), (2, 4), (3, 8), (5, 6), (0, 2), (1, 3), (4, 5), (7, 8), (1, 4),
    (3, 6), (5, 7), (0, 1), (2, 4), (3, 5), (6, 8), (2, 3), (4, 5), (6, 7), (1, 2), (3, 4), (5, 6),
)  # fmt: skip
"""Compare-and-swap steps that sort nine values (sorting network); on whole images much faster than `numpy.sort`."""


@dataclass(frozen=True)
class PageInk:
    """Handwriting of one page.

    ``strength`` is a uint8 raster at `MARK_SCALE` of the straightened page:
    0 = paper or ruled line, 255 = ink as dark as this page's writing usually is.
    """

    strength: np.ndarray
    transform: PageTransform

    def page_point(self, x: float, y: float) -> tuple[float, float]:
        """Raster pixel -> point on the page as it is stored (undoes the straightening)."""
        a, b, c, d, e, f = self.transform.affine()
        x, y = x / MARK_SCALE - c, y / MARK_SCALE - f
        determinant = a * e - b * d
        return (e * x - b * y) / determinant, (a * y - d * x) / determinant


def _shifted(image: np.ndarray, distance: int, axis: int) -> np.ndarray:
    """``image`` moved by ``distance`` pixels along ``axis``, the edge continued."""
    index = np.clip(np.arange(image.shape[axis]) + distance, 0, image.shape[axis] - 1)
    return image[index] if axis == 0 else image[:, index]


def _running_level(contrast: np.ndarray, axis: int) -> np.ndarray:
    """The contrast that runs on along ``axis``: reached by seven of nine samples around each pixel, one pixel wider than found.

    Widening covers lines that wander by a pixel; there a little less is taken
    away, so a stroke next to a line does not lose its edge. Close to the edge
    of the sheet the samples come from further inside: a line ends there and
    would otherwise leave a stub that looks like writing.
    """
    step, count = tuning.LINE_SAMPLE_STEP_PX, contrast.shape[axis]
    inside = 4 * step + tuning.LINE_SHEET_EDGE_PX
    middle = np.clip(np.arange(count), min(inside, count // 2), max(count - 1 - inside, count // 2))
    samples = [np.take(contrast, np.clip(middle + distance * step, 0, count - 1), axis=axis) for distance in range(-4, 5)]
    for low, high in _SORT_OF_NINE:
        samples[low], samples[high] = np.minimum(samples[low], samples[high]), np.maximum(samples[low], samples[high])
    level = samples[tuning.LINE_SAMPLE_RANK]
    beside = np.maximum(_shifted(level, 1, 1 - axis), _shifted(level, -1, 1 - axis))
    return np.maximum(level, (beside * tuning.LINE_BESIDE_SHARE).astype(np.uint8))


def without_ruling(darkest: np.ndarray) -> np.ndarray:
    """Contrast to the paper minus everything that runs on along rows or columns (uint8, straightened raster)."""
    paper = int(np.percentile(darkest[::4, ::4], tuning.MARK_PAPER_PERCENTILE))
    contrast = np.clip(paper - darkest.astype(np.int16), 0, 255).astype(np.uint8)
    ruling = np.maximum(_running_level(contrast, 1), _running_level(contrast, 0))
    return contrast - np.minimum(contrast, ruling)


def normalised(contrast: np.ndarray) -> np.ndarray:
    """Scale the contrast so that this page's usual ink becomes 255: pencil and felt pen then look alike."""
    inked = contrast[contrast > tuning.MARK_INK_CONTRAST]
    usual = max(tuning.MARK_MIN_USUAL_INK, float(np.percentile(inked, 80))) if inked.size else 255.0
    return np.clip(contrast * (255.0 / usual), 0, 255).astype(np.uint8)


def page_ink(darkest: np.ndarray) -> PageInk:
    """Straighten a page and take out its ruling.

    Args:
        darkest: Darkest colour channel per pixel at `MARK_SCALE`
            (`page_raster.rasterize_darkest`).
    """
    height, width = darkest.shape
    small = (max(1, round(width * tuning.ANALYSIS_DPI / tuning.MARK_DPI)), max(1, round(height * tuning.ANALYSIS_DPI / tuning.MARK_DPI)))
    angle = estimate_skew(np.asarray(Image.fromarray(darkest).resize(small, Image.Resampling.BOX)))
    transform = PageTransform(width / MARK_SCALE, height / MARK_SCALE, angle if abs(angle) >= tuning.MIN_ROTATION_DEG else 0.0)
    straight = transform_raster(darkest, transform, MARK_SCALE) if transform.rotation_deg else darkest
    return PageInk(normalised(without_ruling(straight)), transform)
