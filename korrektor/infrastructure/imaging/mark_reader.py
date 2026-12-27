"""Read a page of own paper: which places look like which task mark? (raster -> evidence for `core/domain/mark_sequence`)

Joins the steps ink (`writing_ink`), candidates (`mark_candidates`) and
character model (`mark_classifier`), and adds what the *place* says: marks
stand at the left edge of the writing, hardly ever behind other writing.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np

from korrektor.core.domain.mark_regions import Box
from korrektor.core.domain.mark_sequence import MarkEvidence, Written
from korrektor.core.domain.mark_suggestions import ReadPage
from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.components import Components, find_components
from korrektor.infrastructure.imaging.mark_candidates import MarkCandidate, cut_strip, find_candidates, writing_mask, writing_size
from korrektor.infrastructure.imaging.mark_classifier import LETTERS, NUMBERS, MarkClassifier, MarkReading, load_classifier
from korrektor.infrastructure.imaging.writing_ink import MARK_SCALE, PageInk, page_ink


@dataclass(frozen=True)
class PlaceReading:
    """One candidate with everything known about it.

    ``indent`` is the distance from the left edge of the page's writing and
    ``behind`` tells whether other writing stands to the left on the line.
    """

    candidate: MarkCandidate
    strip: np.ndarray
    reading: MarkReading
    indent: float
    behind: bool


@dataclass(frozen=True)
class PageReading:
    """Ink, written pieces (``left, top, right, bottom`` in raster pixels) and candidate places of one page."""

    ink: PageInk
    writing: np.ndarray
    size: float
    places: list[PlaceReading]


@dataclass(frozen=True)
class ReadPlaces:
    """A read page for the order logic and, for learning, the candidates behind ``page.evidence`` (same order)."""

    page: ReadPage
    places: list[PlaceReading]


def _behind_writing(mask: np.ndarray, candidates: Sequence[MarkCandidate], size: float) -> list[bool]:
    """Does clearly more than a speck stand to the left of the candidate on its line?"""
    ink = np.pad(np.cumsum(np.cumsum(mask, axis=0, dtype=np.int32), axis=1), ((1, 0), (1, 0)))
    result = []
    for c in candidates:
        top, bottom = round(c.y - c.height / 4), round(c.y + c.height / 4)
        end = max(0, round(c.x - tuning.MARK_FREE_LEFT * size))
        result.append(bool(ink[bottom, end] - ink[top, end] > tuning.MARK_BEHIND_INK * size * size))
    return result


def _written_pieces(mask: np.ndarray, components: Components, size: float) -> np.ndarray:
    """Boxes of everything written, specks left out.

    An area that holds several lines together is cut into slices of one writing
    size, so that each line's frame gets only its own part.
    """
    smallest = tuning.WRITING_MIN_SIZE * size
    kept = components.select((components.height >= smallest) | (components.width >= smallest))
    boxes: list[tuple[int, int, int, int]] = []
    for left, top, right, bottom in zip(kept.left, kept.top, kept.right, kept.bottom):
        if bottom - top <= tuning.MARK_TALL * size:
            boxes.append((left, top, right, bottom))
            continue
        for start in range(top, bottom, max(1, round(size))):
            end = min(start + round(size), bottom)
            columns = np.flatnonzero(mask[start:end, left:right].any(axis=0))
            if columns.size:
                boxes.append((left + columns[0], start, left + columns[-1] + 1, end))
    pieces = np.array(boxes, dtype=float).reshape(-1, 4)
    return pieces[_among_writing(pieces, size)]


def _among_writing(pieces: np.ndarray, size: float) -> np.ndarray:
    """Which pieces stand together with more writing? The edges of punched holes and dirt at the edge of the sheet do not.

    Neighbours are found on a coarse grid: pieces of character height in
    touching cells belong to one group, and a group must be as wide as a short
    word when added up. Lower pieces (dots, minus signs, but also remains of
    the squares) form no group, they only belong to one if they lie inside it.
    """
    high = np.flatnonzero(pieces[:, 3] - pieces[:, 1] >= tuning.MARK_MIN_HEIGHT * size)
    kept = np.zeros(len(pieces), dtype=bool)
    if not high.size:
        return kept
    cells = (pieces / (tuning.WRITING_GROUP_CELL * size)).astype(int)
    grid = np.zeros((cells[:, 3].max() + 1, cells[:, 2].max() + 1), dtype=bool)
    for left, top, right, bottom in cells[high]:
        grid[top : bottom + 1, left : right + 1] = True
    groups = find_components(grid)
    widths = pieces[:, 2] - pieces[:, 0]
    for left, top, right, bottom in zip(groups.left, groups.top, groups.right, groups.bottom):
        inside = (cells[:, 0] >= left) & (cells[:, 2] < right) & (cells[:, 1] >= top) & (cells[:, 3] < bottom)
        if widths[high][inside[high]].sum() >= tuning.WRITING_GROUP_WIDTH * size:
            kept |= inside
    return kept


def read_page(darkest: np.ndarray, classifier: MarkClassifier | None = None) -> PageReading:
    """Find and read all candidate places of a page (darkest colour channel at `MARK_SCALE`); without ``classifier`` with the shipped one."""
    ink = page_ink(darkest)
    mask = writing_mask(ink.strength)
    components = find_components(mask)
    size = writing_size(components)
    candidates = find_candidates(mask, components, size)
    strips = [cut_strip(ink.strength, candidate) for candidate in candidates]
    behind = _behind_writing(mask, candidates, size)
    starts = [c.x for c, later in zip(candidates, behind) if not later]
    margin = float(np.percentile(starts, tuning.MARK_MARGIN_PERCENTILE)) if starts else 0.0
    places = [
        PlaceReading(candidate, strip, reading, (candidate.x - margin) / size, later)
        for candidate, strip, reading, later in zip(candidates, strips, (classifier or load_classifier()).read(strips), behind)
    ]
    return PageReading(ink, _written_pieces(mask, components, size), size, places)


def _place_odds(place: PlaceReading) -> float:
    """What the position alone says for or against a mark (log odds)."""
    odds = tuning.MARK_PLACE_ODDS - tuning.MARK_INDENT_PRICE * max(0.0, place.indent - tuning.MARK_FREE_INDENT)
    return max(odds, tuning.MARK_LOWEST_PLACE_ODDS) + (tuning.MARK_BEHIND_ODDS if place.behind else 0.0)


def _evidence(page: PageReading, number: int) -> list[tuple[MarkEvidence, PlaceReading]]:
    """Evidence of all places of page ``number`` that could be a mark, from top to bottom, in page points."""
    result = []
    for place in page.places:
        none = place.reading.score(0, "")
        base = _place_odds(place)
        odds: dict[Written, float] = {}
        for task in range(NUMBERS + 1):
            for letter in ("", *LETTERS):
                if not task and not letter:
                    continue
                value = tuning.MARK_READING_WEIGHT * (place.reading.score(task, letter) - none)
                value = min(value, tuning.MARK_READING_LIMIT) + base
                if value > tuning.MARK_HOPELESS_ODDS:
                    odds[task, letter] = value
        if odds:
            x, y = page.ink.page_point(place.candidate.x, place.candidate.y)
            result.append((MarkEvidence(number, x, y, page.size / MARK_SCALE, odds), place))
    return sorted(result, key=lambda item: item[0].y)


def readable(page: PageReading, number: int) -> ReadPage:
    """The page as the order and region logic of `core` takes it (`readable_places`)."""
    return readable_places(page, number).page


def readable_places(page: PageReading, number: int) -> ReadPlaces:
    """Page ``number`` with everything in page points, and the candidates its evidence comes from."""
    writing: list[Box] = [(*page.ink.page_point(x0, y0), *page.ink.page_point(x1, y1)) for x0, y0, x1, y1 in page.writing]
    transform = page.ink.transform
    found = _evidence(page, number)
    evidence = [item for item, _place in found]
    read = ReadPage(number, transform.source_width, transform.source_height, writing, page.size / MARK_SCALE, evidence)
    return ReadPlaces(read, [place for _item, place in found])
