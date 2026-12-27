"""From read pages of one person to the suggested frames: order of the marks, then their regions (pure).

`ReadPage` is everything the slow part (`infrastructure/imaging/mark_reader`)
knows about a page. As long as the Zuschnitt is open it is kept, so a mark the
teacher completes or corrects only runs the two fast steps again.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from korrektor.core.domain.mark_regions import Box, PlacedMark, SuggestedRegion, WrittenPage, suggest_regions
from korrektor.core.domain.mark_sequence import FoundMark, MarkEvidence, find_marks


@dataclass(frozen=True)
class ReadPage:
    """What is written on one page, in PDF points: boxes of the writing, its size and the places that may be marks."""

    number: int
    width: float
    height: float
    writing: Sequence[Box]
    size: float
    evidence: Sequence[MarkEvidence]


def marks_of(pages: Sequence[ReadPage], tasks: Sequence[str], fixed: Mapping[int, str] | None = None) -> list[tuple[MarkEvidence, FoundMark]]:
    """The marks of one person with the places they stand at, in reading order.

    Args:
        pages: The person's pages in order.
        tasks: The exam's task codes in order.
        fixed: Codes the teacher has settled, by index into the evidence of all pages together.
    """
    evidence = [place for page in pages for place in page.evidence]
    return [(evidence[mark.index], mark) for mark in find_marks(evidence, tasks, fixed)]


def suggest_zuschnitt(pages: Sequence[ReadPage], tasks: Sequence[str], fixed: Mapping[int, str] | None = None) -> list[SuggestedRegion]:
    """Frames for all pages of one person; arguments as in `marks_of`."""
    marks: dict[int, list[PlacedMark]] = {page.number: [] for page in pages}
    for place, mark in marks_of(pages, tasks, fixed):
        marks[place.page].append(PlacedMark(place.y, mark.code))
    written = [WrittenPage(page.number, page.width, page.height, page.writing, page.size, marks[page.number]) for page in pages]
    return suggest_regions(written, tasks)
