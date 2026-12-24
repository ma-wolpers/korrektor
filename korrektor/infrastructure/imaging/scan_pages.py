"""Per-page steps of the Auto-Korrektur: read and measure a page, turn it, compare it, align it.

A `ScannedPage` keeps the analysis raster of one original page together
with what was measured on it (white? deskew angle) and, once decided, the
quarter turn that puts it upright relative to its Grundseite. Every
oriented view of a page goes through `oriented_raster` - i.e. through
`edit_transform` / `PageTransform`, the same geometry the written PDF and
the moved marks use - so what the analysis compares is exactly what the edit will produce.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import fitz
import numpy as np

from korrektor.core.domain.page_geometry import normalize_rotation
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import is_blank, is_empty_grid
from korrektor.infrastructure.imaging.page_raster import fit_to_shape, rasterize_page, transform_raster
from korrektor.infrastructure.imaging.registration import Signature, align_shift, signature, similarity
from korrektor.infrastructure.imaging.skew import estimate_skew
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform

SCALE = tuning.ANALYSIS_DPI / 72.0
"""Analysis raster pixels per PDF point."""


@dataclass
class ScannedPage:
    """One original page of one person's PDF during the analysis."""

    pdf: str
    page: int
    width: float
    height: float
    raster: np.ndarray
    blank: bool
    skew: float = 0.0
    quarter: float = 0.0
    scores: tuple[float, ...] = ()
    _views: dict[tuple[float, float, float], np.ndarray] = field(default_factory=dict, repr=False)

    @property
    def landscape(self) -> bool:
        return self.width > self.height

    def drop_views(self, *, keep_chosen: bool) -> None:
        """Free cached oriented rasters (a few hundred pages would otherwise hold several views each).

        ``keep_chosen`` keeps the upright view without offset, which the
        alignment still needs.
        """
        chosen = self._views.get((self.quarter, 0.0, 0.0)) if keep_chosen else None
        self._views.clear()
        if chosen is not None:
            self._views[(self.quarter, 0.0, 0.0)] = chosen


def read_page(document: fitz.Document, pdf: str, page: int) -> ScannedPage:
    """Rasterize one page and measure it: white page? (then no deskew) otherwise the deskew angle."""
    rect = document.load_page(page - 1).rect
    raster = rasterize_page(document, page, SCALE)
    blank = is_blank(raster)
    return ScannedPage(pdf, page, float(rect.width), float(rect.height), raster, blank, 0.0 if blank else estimate_skew(raster))


def oriented_raster(scanned: ScannedPage, quarter: float, offset_pt: tuple[float, float] = (0.0, 0.0)) -> np.ndarray:
    """The page as the edit ``rotation = skew + quarter``, ``offset`` would write it (cached per view)."""
    key = (quarter, round(offset_pt[0], 3), round(offset_pt[1], 3))
    view = scanned._views.get(key)
    if view is None:
        edit = PageEdit(rotation_deg=scanned.skew + quarter, offset_x_pt=offset_pt[0], offset_y_pt=offset_pt[1])
        transform = edit_transform(scanned.width, scanned.height, edit)
        view = transform_raster(scanned.raster, transform, SCALE)
        scanned._views[key] = view
    return view


def quarter_candidates(scanned: ScannedPage, reference_landscape: bool) -> tuple[float, float]:
    """Upright or upside down; a page whose format differs from the Grundseite needs a quarter turn either way."""
    return (90.0, -90.0) if scanned.landscape != reference_landscape else (0.0, 180.0)


@dataclass
class Reference:
    """One Grundseite: its straight raster (template page, reference page, later the median of all its pages)."""

    raster: np.ndarray
    landscape: bool
    signature: Signature = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.signature = signature(self.raster)


def match_page(scanned: ScannedPage, references: list[Reference]) -> None:
    """Choose the quarter turn under which the page resembles some Grundseite most; keep that turn's scores.

    Sets ``scanned.quarter`` and ``scanned.scores`` (one similarity per
    Grundseite). Signatures of the page are made per reference shape.
    """
    best: tuple[float, float, tuple[float, ...]] | None = None
    for quarter in quarter_candidates(scanned, references[0].landscape):
        view = oriented_raster(scanned, quarter)
        by_shape: dict[tuple[int, int], Signature] = {}
        scores = []
        for reference in references:
            shape = reference.raster.shape
            if shape not in by_shape:
                by_shape[shape] = signature(fit_to_shape(view, shape))
            scores.append(round(similarity(reference.signature, by_shape[shape]), 4))
        if best is None or max(scores) > best[0]:
            best = (max(scores), quarter, tuple(scores))
    scanned.quarter, scanned.scores = best[1], best[2]


def flip(scanned: ScannedPage) -> None:
    """Turn the chosen orientation by 180° (its Grundseite's reference turned out to be upside down)."""
    scanned.quarter = normalize_rotation(scanned.quarter + 180.0)


def shift_to(reference: np.ndarray, scanned: ScannedPage) -> tuple[float, float]:
    """Offset in points (right/down) that lays the upright page onto ``reference`` (top-left anchored like Zuschnitt boxes)."""
    dx, dy = align_shift(reference, fit_to_shape(oriented_raster(scanned, scanned.quarter), reference.shape))
    return -dx / SCALE, -dy / SCALE


def median_reference(pages: list[ScannedPage], offsets: list[tuple[float, float]], shape: tuple[int, int]) -> np.ndarray:
    """Pixelwise median of the aligned pages of one Grundseite: the print stays, individual handwriting drops out."""
    stack = np.stack([fit_to_shape(oriented_raster(page, page.quarter, offset), shape) for page, offset in zip(pages, offsets)])
    return np.median(stack, axis=0).astype(np.uint8)


def empty_grid(scanned: ScannedPage) -> bool:
    """Unwritten grid sheet? Measured on the deskewed page, without a quarter turn."""
    return not scanned.blank and is_empty_grid(oriented_raster(scanned, 0.0))
