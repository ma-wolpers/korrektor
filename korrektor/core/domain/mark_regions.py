"""From task marks to the frames suggested in the Zuschnitt (pure, PDF points).

Everything from a mark down to the next one belongs to its task. The rest are
the habits of people solving tasks:

- A heading ("Aufgabe 2") belongs to the subtask below it.
- A heading without its subtasks stands for all of them ("1.)" -> ``1A-C``), or
  for those before the first one marked ("11", text, "b)" -> ``11A``, ``11B``).
- Writing above the first mark of a page continues the last task of the page
  before; if that is unknown, the text stays empty.

Room around the writing (wishes of the user, 2026-12-27): plenty to the sides, on
the right for comments, but not always the whole width. Above and below a frame
takes the free paper up to the next line and does not cut into it; where lines
touch, a narrow edge stays and frames overlap a little.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from korrektor.core.domain.mark_sequence import TaskOrder
from korrektor.core.domain.task_spec import TaskSpec, format_task_specs

LEAST_RIGHT_EDGE = 0.75
COMMENT_MARGIN = 0.2
"""Least right edge of a frame and least room for comments behind the writing (4 cm on A4), as shares of the page width."""

_SIDE_PAD = 2.0
_LEAST_PAD = 0.35
_MOST_PAD = 1.5
_MARK_HEAD = 0.75
_LEAST_WRITING = 3.0
_LEAST_MARK = 0.3
"""In writing sizes (about 5 mm): free edge on the left, least and most free edge above and below, height of a mark above its middle, width of writing that counts as text
and, under a mark, as anything at all."""

_UNSURE_BELOW = 0.7
"""Suggestions with less certainty get a question mark. On the practice pages (persons for adjusting) that were 45 of 255, half of all wrong ones among them."""

_CODE = re.compile(r"^(\d*)([A-Z]?)$")
Box = tuple[float, float, float, float]
"""``x0, y0, x1, y1`` in points of the page."""


@dataclass(frozen=True)
class PlacedMark:
    """A found mark on its page: ``code`` is ``2C``, ``2`` or ``C``, ``certainty`` as in `mark_sequence.FoundMark`."""

    y: float
    code: str
    certainty: float = 1.0


@dataclass(frozen=True)
class WrittenPage:
    """One page of a person: its size, the boxes of all written characters, the writing size and the marks from top to bottom."""

    number: int
    width: float
    height: float
    writing: Sequence[Box]
    size: float
    marks: Sequence[PlacedMark]


@dataclass(frozen=True)
class SuggestedRegion:
    """A frame to suggest: ``text`` is what the task field gets (``2A``, ``1A-C``, ``C`` or empty), ``certainty`` that of its mark."""

    page: int
    box: Box
    text: str
    certainty: float = 1.0

    @property
    def unsure(self) -> bool:
        """Should the teacher look twice?"""
        return self.certainty < _UNSURE_BELOW


@dataclass(frozen=True)
class _Section:
    """A stretch of a page that belongs to one mark; ``mark`` is ``None`` above the first one."""

    page: WrittenPage
    top: float
    bottom: float
    mark: PlacedMark | None

    @property
    def writing(self) -> list[Box]:
        """The characters whose middle lies in the section."""
        return [box for box in self.page.writing if self.top <= (box[1] + box[3]) / 2 < self.bottom]

    def written_width(self, below: float = 0.0) -> float:
        """Added-up width of the characters below ``below``, in writing sizes: how much is written here?"""
        return sum(box[2] - box[0] for box in self.writing if (box[1] + box[3]) / 2 >= below) / (self.page.size or 1.0)


def _sections(page: WrittenPage) -> list[_Section]:
    """Cut a page at its marks."""
    edges = [0.0, *(max(0.0, mark.y - _MARK_HEAD * page.size) for mark in page.marks), page.height]
    return [_Section(page, top, max(top, bottom), mark) for top, bottom, mark in zip(edges, edges[1:], (None, *page.marks))]


def _parts(code: str) -> tuple[str, str]:
    """``2C`` -> ``("2", "C")``."""
    match = _CODE.match(code)
    return (match[1], match[2]) if match else ("", "")


def _heading_text(number: str, following: str | None, own_text: bool, order: TaskOrder) -> str | None:
    """Task text of a heading ``number``; ``None`` if it only introduces the mark that follows (``following``)."""
    letters = order.letters.get(int(number), [])
    next_number, next_letter = _parts(following or "")
    if next_letter in letters and next_letter and next_number in ("", number):
        before = letters[: letters.index(next_letter)]
        if not before or not own_text:
            return None
        letters = before
    if not letters:
        return number
    return format_task_specs([TaskSpec(f"{number}{letter}", None) for letter in letters])


def _frame(section: _Section) -> Box | None:
    """The frame around the writing of a section; ``None`` if there is hardly any."""
    page, writing = section.page, section.writing
    if section.written_width() < (_LEAST_WRITING if section.mark is None else _LEAST_MARK):
        return None
    left, top = (min(box[side] for box in writing) for side in (0, 1))
    right, bottom = (max(box[side] for box in writing) for side in (2, 3))
    above = max((box[3] for box in page.writing if (box[1] + box[3]) / 2 < section.top), default=-math.inf)
    below = min((box[1] for box in page.writing if (box[1] + box[3]) / 2 >= section.bottom), default=math.inf)

    def pad(gap: float) -> float:
        """Free edge towards a neighbouring line ``gap`` points away."""
        return min(max(gap, _LEAST_PAD * page.size), _MOST_PAD * page.size)

    return (
        max(0.0, left - _SIDE_PAD * page.size),
        max(0.0, top - pad(top - above)),
        min(page.width, max(LEAST_RIGHT_EDGE * page.width, right + COMMENT_MARGIN * page.width)),
        min(page.height, bottom + pad(below - bottom)),
    )


def suggest_regions(pages: Sequence[WrittenPage], tasks: Sequence[str]) -> list[SuggestedRegion]:
    """Frames for all pages of one person, in reading order.

    Args:
        pages: The person's pages in order.
        tasks: The exam's task codes in order.
    """
    order = TaskOrder(tasks)
    sections = [section for page in pages for section in _sections(page)]
    regions: list[SuggestedRegion] = []
    current, certainty = "", 1.0
    introduced_from: float | None = None  # top of a heading that belongs to the next mark of the same page
    for index, section in enumerate(sections):
        if section.mark is not None:
            following = next((later for later in sections[index + 1 :] if later.mark is not None), None)
            current, certainty = section.mark.code, section.mark.certainty
            number, letter = _parts(current)
            if number and not letter:
                own_text = section.written_width(below=section.mark.y + section.page.size) >= _LEAST_WRITING
                text = _heading_text(number, following.mark.code if following else None, own_text, order)
                if text is None and following.page is section.page:
                    introduced_from = section.top
                    continue
                current = text or following.mark.code
            if introduced_from is not None:
                section = replace(section, top=introduced_from)
                introduced_from = None
        if box := _frame(section):
            regions.append(SuggestedRegion(section.page.number, box, current, certainty))
    return regions
