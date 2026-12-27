"""Where could a task mark ("Aufgabe 4", "2a)", "b)") start? And how the character model sees that place.

A mark stands at the start of a line or after a clear gap, so every connected
ink area of character size with free paper to its left is a candidate. This
finds far too many on purpose (every line, many parts of formulas): the
character model (`mark_classifier`) and the order of the tasks
(`core/domain/mark_sequence`) decide, a place missed here is lost for good.

`cut_strip` brings the start of the line to one size, whether somebody writes
large or small. The training (`tools/autozuschnitt`) builds its artificial
lines through the same two functions, so the model learns exactly the pictures
it gets later.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from PIL import Image

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.components import Components


@dataclass(frozen=True)
class MarkCandidate:
    """A place where a mark may start (raster pixels): left edge, middle and height of its first character.

    ``size`` is the writing size of the page.
    """

    x: float
    y: float
    height: float
    size: float


def writing_mask(strength: np.ndarray) -> np.ndarray:
    """Inked pixels, widened by a pixel because removed ruling cuts strokes apart."""
    mask = strength > tuning.MARK_MASK_LEVEL
    wide = mask.copy()
    wide[1:] |= mask[:-1]
    wide[:-1] |= mask[1:]
    wide[:, 1:] |= mask[:, :-1]
    wide[:, :-1] |= mask[:, 1:]
    return wide


def writing_size(components: Components) -> float:
    """Typical height of a digit or capital letter on this page (pixels), 0 without writing."""
    low, high = tuning.MARK_SIZE_RANGE_PX
    heights = components.height
    heights = heights[(heights >= low) & (heights <= high) & (components.width >= low // 3)]
    return float(np.percentile(heights, tuning.MARK_SIZE_PERCENTILE)) if heights.size else 0.0


def _pieces(mask: np.ndarray, components: Components, size: float) -> list[tuple[int, int, int]]:
    """Left edge, top and bottom of everything that could be the first character of a mark.

    Areas much higher than a character hold several lines together (a "g"
    touching the line below, an underline drawn through it). They are looked at
    in overlapping windows of one and a half writing sizes, each with the left
    edge the ink has there.
    """
    pieces: list[tuple[int, int, int]] = []
    window = round(tuning.MARK_WINDOW * size)
    smallest = tuning.MARK_MIN_HEIGHT * size
    solid = components.select(components.height >= smallest)
    for left, top, right, bottom in zip(solid.left, solid.top, solid.right, solid.bottom):
        if bottom - top <= tuning.MARK_TALL * size:
            pieces.append((int(left), int(top), int(bottom)))
            continue
        for start in range(top, bottom - window // 2, max(1, window // 3)):
            part = mask[start : min(start + window, bottom), left:right]
            columns = np.flatnonzero(part.sum(axis=0) > 1)
            if not columns.size:
                continue
            rows = np.flatnonzero(part[:, columns[0] : columns[0] + round(size)].any(axis=1))
            if rows[-1] + 1 - rows[0] >= smallest:
                pieces.append((int(left + columns[0]), int(start + rows[0]), int(start + rows[-1] + 1)))
    return pieces


def find_candidates(mask: np.ndarray, components: Components, size: float) -> list[MarkCandidate]:
    """All places where a mark may start, from top to bottom.

    The paper to the left must be free for `MARK_FREE_LEFT` writing sizes,
    measured over the middle half of the character's height; specks and the
    line above do not block a candidate.

    Args:
        mask: `writing_mask` of the page.
        components: Its connected areas.
        size: `writing_size` of the page.
    """
    if not size:
        return []
    ink = np.pad(np.cumsum(np.cumsum(mask, axis=0, dtype=np.int32), axis=1), ((1, 0), (1, 0)))
    allowed = tuning.MARK_FREE_LEFT_INK * size * size
    found: list[MarkCandidate] = []
    for left, top, bottom in sorted(set(_pieces(mask, components, size)), key=lambda piece: piece[1]):
        quarter = (bottom - top) // 4
        first = max(0, left - round(tuning.MARK_FREE_LEFT * size))
        upper, lower = top + quarter, bottom - quarter
        if ink[lower, left] - ink[upper, left] - ink[lower, first] + ink[upper, first] <= allowed:
            found.append(MarkCandidate(float(left), (top + bottom) / 2, float(bottom - top), size))
    return found


def cut_strip(strength: np.ndarray, candidate: MarkCandidate) -> np.ndarray:
    """The start of the line at one size: uint8 `STRIP_HEIGHT` × `STRIP_WIDTH`, 0 = paper; outside the page is paper.

    Haze weaker than any writing becomes plain paper. Otherwise the model can
    tell the artificial training lines apart by their background: it learned
    "perfectly empty = no mark" and missed marks on clean pages.
    """
    zoom = candidate.size / tuning.STRIP_CHARACTER_PX
    left = candidate.x - tuning.STRIP_LEAD * candidate.size
    top = candidate.y - tuning.STRIP_HEIGHT / 2 * zoom
    first_row, first_column = int(np.floor(top)) - 2, int(np.floor(left)) - 2
    rows, columns = int(np.ceil(tuning.STRIP_HEIGHT * zoom)) + 5, int(np.ceil(tuning.STRIP_WIDTH * zoom)) + 5
    part = np.zeros((rows, columns), dtype=np.uint8)
    height, width = strength.shape
    y0, y1 = max(first_row, 0), min(first_row + rows, height)
    x0, x1 = max(first_column, 0), min(first_column + columns, width)
    if y0 < y1 and x0 < x1:
        part[y0 - first_row : y1 - first_row, x0 - first_column : x1 - first_column] = strength[y0:y1, x0:x1]
    box = (left - first_column, top - first_row, left - first_column + tuning.STRIP_WIDTH * zoom, top - first_row + tuning.STRIP_HEIGHT * zoom)
    strip = np.array(Image.fromarray(part).resize((tuning.STRIP_WIDTH, tuning.STRIP_HEIGHT), Image.Resampling.BILINEAR, box=box))
    strip[strip < tuning.STRIP_HAZE] = 0
    return strip
