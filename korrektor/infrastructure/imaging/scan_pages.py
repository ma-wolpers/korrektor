"""Per-page steps of the Auto-Justierung: read and measure a page, turn it, compare it, align it.

A `ScannedPage` keeps the analysis raster of one original page together
with what was measured on it (white? deskew angle) and, once decided, the
quarter turn that puts it upright relative to its Grundseite. Every
oriented view of a page goes through `oriented_raster` - i.e. through
`edit_transform` / `PageTransform`, the same geometry the written PDF and
the moved marks use - so what the analysis compares is exactly what the edit will produce.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import fitz
import numpy as np

from korrektor.core.domain.page_geometry import normalize_rotation
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import is_blank, is_empty_grid
from korrektor.infrastructure.imaging.page_raster import fit_to_shape, rasterize_page, transform_raster
from korrektor.infrastructure.imaging.registration import Signature, align_shift, signature, similarity
from korrektor.infrastructure.imaging.skew import estimate_skew
from korrektor.infrastructure.imaging.writing_direction import is_upside_down, uprightness
from korrektor.infrastructure.pdf.page_editing import PageEdit, edit_transform

SCALE = tuning.ANALYSIS_DPI / 72.0
"""Analysis raster pixels per PDF point."""


@dataclass
class ScannedPage:
    """One original page of one person's PDF during the analysis.

    ``printed`` says per Grundseite whether its print is really on the page
    (`print_check.confirm_print`); ``None`` without template, where nobody
    knows the bare print. ``turned_by_writing``: ``quarter`` was only guessed
    from the handwriting (`turn_by_writing`).

    ``new``: came with a Nachscan; with the old pages of the same person it may be there
    twice, once per scan. ``fixed``: stays exactly as it lies ("Nur neue Seiten"), so it is
    compared only the way it is and never turned. ``lean`` is the measured deskew angle of
    every page, ``skew`` the one that is corrected (0 for a fixed page). ``marked``: carries correction marks.
    ``assumed``: is a Grundseite only because of its place, its print was not found; never used to measure where others belong.
    """

    pdf: str
    page: int
    width: float
    height: float
    raster: np.ndarray
    blank: bool
    skew: float = 0.0
    lean: float = 0.0
    marked: bool = False
    assumed: bool = False
    new: bool = False
    fixed: bool = False
    quarter: float = 0.0
    scores: tuple[float, ...] = ()
    printed: tuple[bool, ...] | None = None
    turned_by_writing: bool = False
    quarter_scores: dict[float, list[float]] = field(default_factory=dict, repr=False)
    _views: dict[tuple[float, float, float], np.ndarray] = field(default_factory=dict, repr=False)
    _signatures: dict[tuple[float, tuple[int, int]], Signature] = field(default_factory=dict, repr=False)

    @property
    def landscape(self) -> bool:
        return self.width > self.height

    @property
    def scan(self) -> tuple[str, bool]:
        """Which scan the page belongs to: a person has an old one and, after a Nachscan, a new one."""
        return self.pdf, self.new

    def latest_score(self) -> float:
        """Similarity to the last Grundseite of the latest `match_page` call, under its better quarter turn."""
        return max(scores[-1] for scores in self.quarter_scores.values())

    def drop_signatures(self) -> None:
        """Free the cached signatures once the page has been compared with every Grundseite."""
        self._signatures.clear()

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
    lean = 0.0 if blank else estimate_skew(raster)
    return ScannedPage(pdf, page, float(rect.width), float(rect.height), raster, blank, skew=lean, lean=lean)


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


def quarter_candidates(scanned: ScannedPage, reference_landscape: bool) -> tuple[float, ...]:
    """Upright or upside down; a page whose format differs from the Grundseite needs a quarter turn either way. A fixed page: as it is."""
    if scanned.fixed:
        return (0.0,)
    return (90.0, -90.0) if scanned.landscape != reference_landscape else (0.0, 180.0)


@dataclass
class Reference:
    """One Grundseite: its straight raster (a template page, or the print several submissions share)."""

    raster: np.ndarray
    landscape: bool
    signature: Signature = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self.signature = signature(self.raster)

    def turned(self) -> "Reference":
        """The same Grundseite turned by 180° (it turned out to be upside down)."""
        return Reference(np.rot90(self.raster, 2).copy(), self.landscape)


def _compare(scanned: ScannedPage, quarter: float, reference: Reference) -> float:
    """Similarity of the page under ``quarter`` to one Grundseite (page signatures are cached per turn and shape)."""
    key = (quarter, reference.raster.shape)
    if key not in scanned._signatures:
        scanned._signatures[key] = signature(fit_to_shape(oriented_raster(scanned, quarter), reference.raster.shape))
    return round(similarity(reference.signature, scanned._signatures[key]), 4)


def resemblance(scanned: ScannedPage, reference: Reference) -> tuple[float, float]:
    """``(score, quarter)`` of the page against a single page, under the quarter turn that fits better."""
    return max((_compare(scanned, quarter, reference), quarter) for quarter in quarter_candidates(scanned, reference.landscape))


def match_page(scanned: ScannedPage, references: Sequence[Reference]) -> None:
    """Choose the quarter turn under which the page resembles some Grundseite most; keep that turn's scores.

    Sets ``scanned.quarter`` and ``scanned.scores`` (one similarity per
    Grundseite). ``references`` may have grown since the last call (search
    without template): only the new ones are compared.
    """
    turns = quarter_candidates(scanned, references[0].landscape)
    for quarter in turns:
        scores = scanned.quarter_scores.setdefault(quarter, [])
        scores.extend(_compare(scanned, quarter, reference) for reference in references[len(scores) :])
    scanned.quarter = max(turns, key=lambda quarter: max(scanned.quarter_scores[quarter]))
    scanned.scores = tuple(scanned.quarter_scores[scanned.quarter])


def flip(scanned: ScannedPage) -> None:
    """Turn the chosen orientation by 180° (its Grundseite's reference turned out to be upside down)."""
    scanned.quarter = normalize_rotation(scanned.quarter + 180.0)


def shift_to(reference: np.ndarray, scanned: ScannedPage) -> tuple[float, float]:
    """Offset in points (right/down) that lays the upright page onto ``reference`` (top-left anchored like Zuschnitt boxes)."""
    dx, dy = align_shift(reference, fit_to_shape(oriented_raster(scanned, scanned.quarter), reference.shape))
    return -dx / SCALE, -dy / SCALE


def common_part(pages: Sequence[ScannedPage], offsets: Sequence[tuple[float, float]], shape: tuple[int, int]) -> np.ndarray:
    """What the aligned scans of one page have in common: the print stays, individual handwriting drops out.

    Pixelwise median; of only two scans the lighter pixel, because their median
    would keep both handwritings at half strength.
    """
    stack = np.stack([fit_to_shape(oriented_raster(page, page.quarter, offset), shape) for page, offset in zip(pages, offsets)])
    return np.max(stack, axis=0) if len(stack) == 2 else np.median(stack, axis=0).astype(np.uint8)


def empty_grid(scanned: ScannedPage) -> bool:
    """Unwritten grid sheet? Measured on the deskewed page, without a quarter turn."""
    return not scanned.blank and is_empty_grid(oriented_raster(scanned, 0.0))


def turn_by_writing(pages: Sequence[ScannedPage]) -> bool:
    """Turn ``pages`` together by 180° if their writing says they are upside down (`writing_direction`); True if turned.

    ``pages`` are one page without Grundseite, or all scans of the same
    Grundseite: those lie the same way, so their evidence is averaged.
    """
    evidence = [uprightness(oriented_raster(page, page.quarter)) for page in pages if not page.blank]
    if not evidence or not is_upside_down(sum(evidence) / len(evidence)):
        return False
    for page in pages:
        flip(page)
        page.turned_by_writing = True
    return True
