"""Which way up is a written page? For pages no print can tell: Zusatzblätter, solutions on own paper.

Nothing is read, the layout of the writing decides (idea of the user, 2026-12-25).
German is written from the left margin and from the top of the sheet:

- **margins:** all lines start at about the same place on the left and end
  anywhere on the right. If the *right* side is the even one, the page is
  upside down.
- **start:** a sheet that is not full is empty at the bottom. Empty space at
  the *top* speaks for upside down.

Both are measured on the ink without ruled lines (`page_content.content_mask`)
and add up to one signed number (`uprightness`), which changes its sign when the
page is turned. Only a clear value counts (`is_upside_down`): a wrongly turned
page is worse than one the teacher turns by hand.

GRENZE: the page must have at least two lines of writing. Drawings, single
words, centred text and sheets written sideways have no clear layout and
stay as they are.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.page_content import content_mask


@dataclass(frozen=True)
class _Lines:
    """The written lines of a page: vertical centre, first and last inked column of each (pixels)."""

    middle: np.ndarray
    left: np.ndarray
    right: np.ndarray


def _moving_average(values: np.ndarray, size: int) -> np.ndarray:
    """Average over ``size`` (odd) neighbours, the ends continued."""
    return np.convolve(np.pad(values, size // 2, mode="edge"), np.ones(size) / size, "valid")


def _line_structure(ink: np.ndarray, axis: int) -> float:
    """How strongly the ink is grouped into lines: spread of the profile between stroke width and line distance."""
    profile = ink.mean(axis=axis)
    return float((_moving_average(profile, tuning.WRITING_STROKE_PX) - _moving_average(profile, tuning.WRITING_LINE_PX)).std())


def _written_lines(ink: np.ndarray) -> _Lines:
    """Split the page into written lines: runs of rows with clearly more ink than the gaps between them.

    The outermost 1 % of a line's inked columns are ignored on both sides, so
    a speck in the margin is not taken for the start of the line.
    """
    profile = np.convolve(ink.sum(axis=1).astype(np.float64), (0.25, 0.5, 0.25), "same")
    inked = profile[profile > 0]
    limit = max(2.0, 0.25 * float(np.percentile(inked, 75))) if inked.size else np.inf
    edges = np.flatnonzero(np.diff(np.concatenate(([0], (profile > limit).astype(np.int8), [0]))))
    middle, left, right = [], [], []
    for top, bottom in zip(edges[::2], edges[1::2]):
        columns = np.flatnonzero(ink[top:bottom].any(axis=0))
        if bottom - top < tuning.WRITING_LINE_MIN_HEIGHT_PX or columns.size < tuning.WRITING_LINE_MIN_WIDTH_PX:
            continue
        middle.append((top + bottom) / 2)
        left.append(np.percentile(columns, 1))
        right.append(np.percentile(columns, 99))
    return _Lines(np.array(middle), np.array(left), np.array(right))


def _raggedness(middle: np.ndarray, margin: np.ndarray) -> float:
    """Mean deviation (pixels) of the line ends from their common margin.

    Free handwriting drifts: the margin slowly wanders sideways down the page.
    With enough lines this slope (median over all pairs, at most
    `WRITING_MAX_DRIFT`) is taken out first.
    """
    if middle.size >= tuning.WRITING_DRIFT_MIN_LINES:
        first, second = np.triu_indices(middle.size, 1)
        drift = float(np.median((margin[second] - margin[first]) / (middle[second] - middle[first])))
        margin = margin - np.clip(drift, -tuning.WRITING_MAX_DRIFT, tuning.WRITING_MAX_DRIFT) * (middle - middle.mean())
    return float(np.abs(margin - np.median(margin)).mean())


def uprightness(raster: np.ndarray) -> float:
    """Evidence that a deskewed page raster is the right way up: about -1.5 (upside down) to 1.5 (upright), 0 = cannot say.

    Margins count up to ±1, the empty space above and below up to ±0.5.
    """
    ink = content_mask(raster, tuning.GRID_WRITING_CONTRAST)
    rows = np.flatnonzero(ink.sum(axis=1) > 2)
    if not rows.size or _line_structure(ink, 1) < tuning.WRITING_MIN_LINE_STRUCTURE * _line_structure(ink, 0):
        return 0.0
    lines = _written_lines(ink)
    if lines.middle.size < 2:
        return 0.0
    height, width = ink.shape
    left, right = _raggedness(lines.middle, lines.left), _raggedness(lines.middle, lines.right)
    margins = (right - left) / (right + left + tuning.WRITING_EVEN_MARGIN * width)
    space = ((height - 1 - rows[-1]) - rows[0]) / height
    return float(margins + 0.5 * np.clip(space / tuning.WRITING_CLEAR_SPACE, -1.0, 1.0))


def is_upside_down(evidence: float) -> bool:
    """Is an `uprightness` clear enough to turn the page?"""
    return evidence <= -tuning.WRITING_MIN_EVIDENCE
