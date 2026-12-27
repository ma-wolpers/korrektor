"""From task marks to the frames suggested in the Zuschnitt (pure, PDF points).

Everything from a mark down to the next one belongs to its task. The rest are
the habits of people solving tasks:

- A heading ("Aufgabe 2") belongs to the subtask below it.
- A heading without its subtasks stands for all of them ("1.)" -> ``1A-C``), or
  for those before the first one marked ("11", text, "b)" -> ``11A``, ``11B``).
- Writing above the first mark of a page continues the last task of the page
  before; if that is unknown, the text stays empty.

Frames do not take the whole width: up to the golden section of the page, or up
to the end of the writing plus some room for comments, whichever is further
right. There is plenty of room around the writing on the other sides as well,
even if frames overlap because of it (wishes of the user, 2026-12-27).
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace

from korrektor.core.domain.mark_sequence import TaskOrder
from korrektor.core.domain.task_spec import TaskSpec, format_task_specs

GOLDEN_SECTION = 0.618
COMMENT_MARGIN = 0.12
"""Least right edge of a frame and least room for comments behind the writing (2.5 cm on A4), as shares of the page width."""

_PAD = 1.5
_MARK_HEAD = 0.75
_LEAST_WRITING = 3.0
_LEAST_MARK = 0.3
"""In writing sizes: free edge around the writing (about 8 mm), height of a mark above its middle, width of writing that counts as text
and, under a mark, as anything at all."""

_CODE = re.compile(r"^(\d*)([A-Z]?)$")
Box = tuple[float, float, float, float]
"""``x0, y0, x1, y1`` in points of the page."""


@dataclass(frozen=True)
class PlacedMark:
    """A found mark on its page: ``code`` is ``2C``, ``2`` or ``C``."""

    y: float
    code: str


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
    """A frame to suggest: ``text`` is what the task field gets (``2A``, ``1A-C``, ``C`` or empty)."""

    page: int
    box: Box
    text: str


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
    """The frame around the writing of a section; ``None`` if there is hardly any.

    Only the sheet limits the free edge, so a frame reaches into its neighbours.
    """
    page, writing = section.page, section.writing
    if section.written_width() < (_LEAST_WRITING if section.mark is None else _LEAST_MARK):
        return None
    pad = _PAD * page.size
    left, top = (max(0.0, min(box[side] for box in writing) - pad) for side in (0, 1))
    right = max(GOLDEN_SECTION * page.width, max(box[2] for box in writing) + COMMENT_MARGIN * page.width)
    return left, top, min(page.width, right), min(page.height, max(box[3] for box in writing) + pad)


def suggest_regions(pages: Sequence[WrittenPage], tasks: Sequence[str]) -> list[SuggestedRegion]:
    """Frames for all pages of one person, in reading order.

    Args:
        pages: The person's pages in order.
        tasks: The exam's task codes in order.
    """
    order = TaskOrder(tasks)
    sections = [section for page in pages for section in _sections(page)]
    regions: list[SuggestedRegion] = []
    current = ""
    introduced_from: float | None = None  # top of a heading that belongs to the next mark of the same page
    for index, section in enumerate(sections):
        if section.mark is not None:
            following = next((later for later in sections[index + 1 :] if later.mark is not None), None)
            current = section.mark.code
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
            regions.append(SuggestedRegion(section.page.number, box, current))
    return regions
