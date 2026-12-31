"""Grayscale rasters of PDF pages, their edit transformation and the dark-wins composite.

A raster is a 2-D ``numpy.uint8`` array (0 = black, 255 = white) of the
*visible* page (PyMuPDF renders ``/Rotate`` in), at ``scale`` pixels per PDF
point. Pixel edges lie on integer coordinates, so a point ``(x, y)`` in PDF
points sits at pixel coordinate ``(x·scale, y·scale)`` - the same convention
in `rasterize_page` and `transform_raster`.

`transform_raster` applies a `PageTransform` through its one affine formula
(`PageTransform.affine`), so the Auto-Justierung analysis and the Superseite
overlay of the Scan-Werkstatt place content exactly where
`render_edited_page`/`write_edited_pdf` and the mark re-mapping put it.
"""

from __future__ import annotations

from collections.abc import Sequence

import fitz
import numpy as np
from PIL import Image

from korrektor.core.domain.page_geometry import PageTransform

WHITE = 255
_PREFILTER_RATIO = 1.25
"""Shrinking by more than this is box-filtered first (`transform_raster`)."""


def pixmap_to_array(pixmap: fitz.Pixmap) -> np.ndarray:
    """Copy a one-channel (grayscale, no alpha) pixmap into a ``(height, width)`` uint8 array (row stride removed)."""
    if pixmap.n != 1:
        raise ValueError(f"Graustufen-Pixmap erwartet, nicht {pixmap.n} Kanäle")
    rows = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.stride)
    return rows[:, : pixmap.width].copy()


def array_to_pixmap(raster: np.ndarray) -> fitz.Pixmap:
    """Grayscale array -> PyMuPDF pixmap (for callers that encode PPM/PhotoImage from pixmaps)."""
    height, width = raster.shape
    return fitz.Pixmap(fitz.csGRAY, width, height, np.ascontiguousarray(raster, dtype=np.uint8).tobytes(), False)


def rasterize_page(document: fitz.Document, page_number: int, scale: float) -> np.ndarray:
    """Grayscale raster of 1-based page ``page_number`` as it is seen (``/Rotate`` applied), ``scale`` px per point.

    Annotations (Korrektor's marks) are left out, as in the written page: a corrected
    page has to be compared by its print and writing.
    """
    page = document.load_page(page_number - 1)
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False, annots=False)
    return pixmap_to_array(pixmap)


def rasterize_darkest(page: fitz.Page, scale: float, clip: fitz.Rect | None = None) -> np.ndarray:
    """``page`` as it is seen, ``scale`` px per point: each pixel takes its darkest colour channel and annotations (Korrektor's marks) are left out.

    Every pen is dark in at least one channel, while gray mixes a light blue
    or green stroke with the paper. Basis of reading handwriting
    (`writing_ink`) and the crosses in check boxes (`checkbox_detection`, with
    ``clip``: only that rectangle of the page, in points).
    """
    pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, clip=clip, alpha=False, annots=False)
    rows = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.stride)
    return rows[:, : pixmap.width * pixmap.n].reshape(pixmap.height, pixmap.width, pixmap.n).min(axis=2)


def transform_raster(raster: np.ndarray, transform: PageTransform, scale: float, target_scale: float | None = None) -> np.ndarray:
    """Raster of the *edited* page: ``raster`` (source page at ``scale``) moved by ``transform``, bilinear, uncovered = white.

    The output has the edited page size (`PageTransform.target_size`) at
    ``target_scale`` (default: ``scale``) - the Superseite overlay keeps its
    rasters at one cached resolution and draws them at the canvas scale.
    Pillow's affine transform pulls every output pixel from the input, so it
    needs the inverse map; it is derived here from `PageTransform.affine`
    (the one formula): output px / target_scale -> page points -> inverse
    affine -> source points × scale. Shrinking by more than
    `_PREFILTER_RATIO` box-filters first, else thin lines would vanish.
    """
    out_scale = scale if target_scale is None else target_scale
    image = Image.fromarray(np.ascontiguousarray(raster, dtype=np.uint8), mode="L")
    scale_x = scale_y = scale
    if scale / out_scale > _PREFILTER_RATIO:
        # The affine sampling has no anti-aliasing: shrinking much would drop thin lines at random.
        reduced = (max(1, round(image.width * out_scale / scale)), max(1, round(image.height * out_scale / scale)))
        scale_x, scale_y = scale * reduced[0] / image.width, scale * reduced[1] / image.height
        image = image.resize(reduced, Image.Resampling.BOX)
    a, b, c, d, e, f = transform.affine()
    determinant = a * e - b * d
    inv_a, inv_b, inv_d, inv_e = e / determinant, -b / determinant, -d / determinant, a / determinant
    coefficients = (
        inv_a * scale_x / out_scale,
        inv_b * scale_x / out_scale,
        -(inv_a * c + inv_b * f) * scale_x,
        inv_d * scale_y / out_scale,
        inv_e * scale_y / out_scale,
        -(inv_d * c + inv_e * f) * scale_y,
    )
    target_width, target_height = transform.target_size
    size = (max(1, round(target_width * out_scale)), max(1, round(target_height * out_scale)))
    moved = image.transform(size, Image.Transform.AFFINE, coefficients, resample=Image.Resampling.BILINEAR, fillcolor=WHITE)
    return np.asarray(moved, dtype=np.uint8)


def dark_wins(rasters: Sequence[np.ndarray]) -> np.ndarray:
    """Composite of equally sized rasters: every pixel takes the darkest value (ink of every page stays visible).

    The one Superseite rule - the Zuschnitt/Korrektur composite
    (`_build_superposed_pixmap`) and the Scan-Werkstatt overlay both use it.
    """
    if not rasters:
        raise ValueError("dark_wins braucht mindestens ein Raster")
    shape = rasters[0].shape
    if any(raster.shape != shape for raster in rasters):
        raise ValueError("dark_wins: Raster unterschiedlicher Größe")
    return np.minimum.reduce([np.asarray(raster, dtype=np.uint8) for raster in rasters])


def fit_to_shape(raster: np.ndarray, shape: tuple[int, int]) -> np.ndarray:
    """Crop/pad ``raster`` (top-left anchored, white padding) to ``shape`` - pages of slightly different size can then be overlaid."""
    height, width = shape
    result = np.full((height, width), WHITE, dtype=np.uint8)
    rows, cols = min(height, raster.shape[0]), min(width, raster.shape[1])
    result[:rows, :cols] = raster[:rows, :cols]
    return result


def box_blur(image: np.ndarray, radius: int) -> np.ndarray:
    """Separable box blur with edge padding (``radius`` pixels each side), via cumulative sums (no Python loop).

    Shared by the matching signatures (`registration`) and the local paper
    level of the content measures (`page_content`).
    """
    size = 2 * radius + 1
    result = np.pad(image.astype(np.float64), radius, mode="edge")
    for axis in (0, 1):
        sums = np.cumsum(result, axis=axis)
        sums = np.concatenate([np.zeros_like(np.take(sums, [0], axis=axis)), sums], axis=axis)
        result = (np.take(sums, range(size, sums.shape[axis]), axis=axis) - np.take(sums, range(0, sums.shape[axis] - size), axis=axis)) / size
    return result.astype(np.float32)
