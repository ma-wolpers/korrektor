"""Printer scale of a scan laid onto the printed exam (Auto-Justierung "Mit Blattwerk-Klausur").

Printers shrink a page by a few per cent ("an Seite anpassen"), some copiers
enlarge it a little. A shift alone then leaves the regions of the printed exam a
writing line off at the page edges (spike 2.8: 7-31 pt at 94-97 %), so with a
printed reference the Auto-Justierung also measures the scale. Two steps:

1. Search (`fit_scale`): for every printer scale ``s`` between
   `tuning.PRINT_SCALE_MIN` and `tuning.PRINT_SCALE_MAX` the upright page is
   enlarged back by ``1/s`` around its center and laid onto the reference
   (`registration.Aligner`: how much of the reference's print it covers there); the best
   coarse step is refined between its neighbours and by a parabola. Robust,
   but flat near the optimum: at 50 dpi a 0.5 % change moves a corner by one
   pixel only.
2. Direct measurement (`residual_scale`): at the found scale and shift every tile
   of a grid with print is aligned on its own (sub-pixel). A page still a little too
   small shows displacements pointing to the center, proportional to the
   distance from it. A least-squares fit of shift + scale + small rotation over
   the tiles gives the residual scale; tiles without print (empty writing space)
   or without a believable match are left out, a tile that disagrees with the
   others is dropped once.

Every view goes through `edit_transform` / `PageTransform`, the geometry the
written PDF and the moved marks use, so the measured scale is exactly what the
edit produces. Only for a printed reference: against other scans (no template)
nothing says which size is right (GRENZE in `scan_auto_adjust`).
"""

from __future__ import annotations

import numpy as np

from korrektor.core.domain.page_geometry import PageTransform
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_raster import fit_to_shape, transform_raster
from korrektor.infrastructure.imaging.registration import Aligner, align_shift, content_raster, phase_shift
from korrektor.infrastructure.imaging.scan_pages import SCALE, ScannedPage
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform


def fit_scale(reference: np.ndarray, scanned: ScannedPage, *, search: bool = True) -> tuple[float, tuple[float, float]]:
    """Scale and offset (points) that lay the upright page onto ``reference``, a page of the printed exam it came from.

    Args:
        reference: Analysis raster of the printed exam's page (`scan_pages.SCALE`).
        scanned: The page, deskewed and with its quarter turn decided.
        search: ``False`` skips step 1: enough when both are scans of the same print, whose
            sizes differ only by what two scanners make of a sheet (about 1 %).

    Returns:
        ``(scale, offset)``: the `PageEdit.scale` (enlarges a shrunk print back;
        1.0 when the change would be below `tuning.MIN_SCALE_CHANGE`, the page then
        stays a 1:1 copy) and the offset at that scale, as `scan_pages.shift_to` gives it.
    """
    scale = 1.0 / _printed_scale(reference, scanned) if search else 1.0
    for _round in range(tuning.PRINT_SCALE_TILE_ROUNDS):
        residual = residual_scale(reference, scanned, scale)
        scale *= 1.0 if residual is None else 1.0 / (1.0 + residual)
    if abs(scale - 1.0) < tuning.MIN_SCALE_CHANGE:
        scale = 1.0
    return round(float(scale), 4), _offset(reference, scanned, scale)


def _printed_scale(reference: np.ndarray, scanned: ScannedPage) -> float:
    """Step 1 of `fit_scale`: the printer scale at which the page, enlarged back, covers most of ``reference``."""
    step = tuning.PRINT_SCALE_STEP
    aligner, upright = Aligner(content_raster(reference)), _upright_view(scanned, 1.0)
    content, (height, width) = content_raster(upright), (side / SCALE for side in upright.shape)

    def fit(printed: float) -> float:
        """How much of the reference the page covers, once enlarged back from ``printed`` and laid onto it."""
        enlarged = transform_raster(content, PageTransform(width, height, 0.0, scale=1.0 / printed), SCALE)
        return aligner.fit(fit_to_shape(enlarged, reference.shape))[2]

    coarse = list(np.arange(tuning.PRINT_SCALE_MIN, tuning.PRINT_SCALE_MAX + step / 2, step))
    heights = [fit(printed) for printed in coarse]
    best = int(np.argmax(heights))
    low, high = coarse[max(best - 1, 0)], coarse[min(best + 1, len(coarse) - 1)]
    fine = list(np.linspace(low, high, tuning.PRINT_SCALE_REFINE_STEPS + 1))
    heights = [fit(printed) for printed in fine]
    best = int(np.argmax(heights))
    printed = fine[best]
    if 0 < best < len(fine) - 1:
        left, middle, right = heights[best - 1], heights[best], heights[best + 1]
        curvature = left - 2 * middle + right
        if curvature < 0:
            printed += 0.5 * (left - right) / curvature * (fine[1] - fine[0])
    return float(printed)


def residual_scale(reference: np.ndarray, scanned: ScannedPage, scale: float = 1.0) -> float | None:
    """How much larger than ``reference`` the upright page still is at ``scale``, measured per tile (module docstring, step 2).

    ``k`` = 0.01 means: one per cent too large; ``1 / (1 + k)`` undoes it. Also
    the check whether an already edited page lies on the print
    (`template_alignment`, at ``scale`` 1).

    Per tile with print (`tuning.PRINT_SCALE_TILE_MIN_INK`): its displacement
    ``(dx, dy)`` and ``q``, the ink centroid of the reference tile relative to the
    page center (where its windowed correlation measures). Model
    ``dx = tx + k·qx - r·qy``, ``dy = ty + k·qy + r·qx``: common shift ``t``,
    residual scale ``k`` (content ``1 + k`` times the reference), small rotation
    ``r``. The view already carries the page's common shift, so a tile moved by
    more than `tuning.PRINT_SCALE_TILE_MAX_PX` found something else (its print
    repeats, or handwriting dominates it) and is left out. Solved by least
    squares; tiles off by more than `tuning.PRINT_SCALE_TILE_OUTLIER_PX` are
    dropped once and the fit repeated.

    Returns:
        ``k``, or ``None`` when the tiles do not tell (fewer than
        `tuning.PRINT_SCALE_MIN_TILES` usable, too little spread): then the
        search result stands.
    """
    view = laid_view(scanned, scale, _offset(reference, scanned, scale), reference.shape)
    rows_count, columns_count = tuning.PRINT_SCALE_TILES
    height, width = reference.shape
    tile_height, tile_width = height // rows_count, width // columns_count
    window = np.outer(np.hanning(tile_height), np.hanning(tile_width))
    rows, columns = np.indices((tile_height, tile_width))
    measured: list[tuple[float, float, float, float]] = []
    for row in range(rows_count):
        for column in range(columns_count):
            top, left = row * tile_height, column * tile_width
            part = reference[top : top + tile_height, left : left + tile_width]
            ink = (255.0 - part.astype(np.float64)) * window
            if ink.mean() < tuning.PRINT_SCALE_TILE_MIN_INK:
                continue
            dx, dy = phase_shift(part, view[top : top + tile_height, left : left + tile_width])
            if max(abs(dx), abs(dy)) > tuning.PRINT_SCALE_TILE_MAX_PX:
                continue
            qx = left + float((ink * columns).sum() / ink.sum()) - width / 2
            qy = top + float((ink * rows).sum() / ink.sum()) - height / 2
            measured.append((qx, qy, dx, dy))
    return _fit_residual_scale(measured, spread=tuning.PRINT_SCALE_MIN_SPREAD * height)


def _fit_residual_scale(measured: list[tuple[float, float, float, float]], *, spread: float) -> float | None:
    """Least-squares ``k`` of `residual_scale`'s model from ``(qx, qy, dx, dy)`` per tile; ``None`` if they do not tell.

    ``spread``: the tiles must reach at least this far apart (pixels) - two
    neighbouring tiles cannot tell a scale from a shift.
    """
    for _attempt in range(2):
        if len(measured) < tuning.PRINT_SCALE_MIN_TILES:
            return None
        points = np.array([(qx, qy) for qx, qy, _dx, _dy in measured])
        if float(np.ptp(points, axis=0).max()) < spread:
            return None
        matrix, values = [], []
        for qx, qy, dx, dy in measured:
            matrix += [(1.0, 0.0, qx, -qy), (0.0, 1.0, qy, qx)]
            values += [dx, dy]
        solution, *_rest = np.linalg.lstsq(np.array(matrix), np.array(values), rcond=None)
        residuals = np.abs(np.array(matrix) @ solution - np.array(values)).reshape(-1, 2).max(axis=1)
        keep = residuals <= tuning.PRINT_SCALE_TILE_OUTLIER_PX
        if keep.all():
            return float(solution[2])
        measured = [entry for entry, kept in zip(measured, keep) if kept]
    return None


def laid_view(scanned: ScannedPage, scale: float, offset_pt: tuple[float, float], shape: tuple[int, int]) -> np.ndarray:
    """The upright page with the placement `fit_scale` found, on a raster of the reference's ``shape``."""
    return fit_to_shape(_upright_view(scanned, scale, offset_pt), shape)


def straight_view(scanned: ScannedPage) -> np.ndarray:
    """The page upright and straight for comparing it with another scan - also a fixed page, which itself stays as askew as it is."""
    edit = PageEdit(rotation_deg=scanned.lean + scanned.quarter)
    return transform_raster(scanned.raster, edit_transform(scanned.width, scanned.height, edit), SCALE)


def _upright_view(scanned: ScannedPage, scale: float, offset_pt: tuple[float, float] = (0.0, 0.0)) -> np.ndarray:
    """The page deskewed and turned upright at ``scale``, shifted by ``offset_pt``, drawn at `scan_pages.SCALE`; not cached."""
    edit = PageEdit(rotation_deg=scanned.skew + scanned.quarter, scale=scale, offset_x_pt=offset_pt[0], offset_y_pt=offset_pt[1])
    return transform_raster(scanned.raster, edit_transform(scanned.width, scanned.height, edit), SCALE)


def _offset(reference: np.ndarray, scanned: ScannedPage, scale: float) -> tuple[float, float]:
    """Offset in points that lays the upright page at ``scale`` onto ``reference``."""
    dx, dy = align_shift(reference, fit_to_shape(_upright_view(scanned, scale), reference.shape))
    return -dx / SCALE, -dy / SCALE
