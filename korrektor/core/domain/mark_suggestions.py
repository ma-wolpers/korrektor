"""From read pages of one person to the suggested frames: order of the marks, then their regions (pure).

`ReadPage` is everything the slow part (`infrastructure/imaging/mark_reader`)
knows about a page. As long as the Zuschnitt is open it is kept, so a frame the
teacher completes or corrects only runs the two fast steps again.

A `SettledFrame` is known. What the reader thinks inside of it no longer
matters: there the frame's own tasks stand in the order of the marks, also if
nobody can read a mark in it or its page was never read. The suggestions around
it follow from that, so completing one "C" to "2C" turns the "D" below into "2D".
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from korrektor.core.domain.mark_regions import Box, PlacedMark, SuggestedRegion, WrittenPage, suggest_regions
from korrektor.core.domain.mark_sequence import FoundMark, MarkEvidence, TaskOrder, find_marks, written_form

_ROW_STEP = 0.01
"""Points between the tasks of one settled frame: they stand at the same place, but one after the other."""


@dataclass(frozen=True)
class ReadPage:
    """What is written on one page, in PDF points: boxes of the writing, its size and the places that may be marks."""

    number: int
    width: float
    height: float
    writing: Sequence[Box]
    size: float
    evidence: Sequence[MarkEvidence]


@dataclass(frozen=True)
class SettledFrame:
    """A frame whose tasks the teacher has decided: a saved region or an open frame with typed tasks (codes in order)."""

    page: int
    box: Box
    codes: tuple[str, ...]


def _overlap(one: Box, other: Box) -> float:
    """How much of the lower one of two boxes the other one covers from top to bottom (0-1)."""
    shared = min(one[3], other[3]) - max(one[1], other[1])
    return max(0.0, shared) / max(min(one[3] - one[1], other[3] - other[1]), 1e-9)


def _with_settled(pages: Sequence[ReadPage], order: TaskOrder, settled: Sequence[SettledFrame]) -> tuple[list[MarkEvidence], dict[int, str]]:
    """The places of all pages in reading order with the settled frames in them, and the codes fixed by those.

    Tasks the order cannot contain (``2.1A``, a task missing in the list) are
    left out: they say nothing about the marks around them.
    """
    places = [
        (place, "")
        for page in pages
        for place in page.evidence
        if not any(frame.page == place.page and frame.box[1] <= place.y <= frame.box[3] for frame in settled)
    ]
    for frame in settled:
        known = [code for code in frame.codes if order.step((0, ""), written_form(code))]
        places += [(MarkEvidence(frame.page, frame.box[0], frame.box[1] + row * _ROW_STEP, 0.0, {}), code) for row, code in enumerate(known)]
    places.sort(key=lambda item: (item[0].page, item[0].y))
    return [place for place, _code in places], {index: code for index, (_place, code) in enumerate(places) if code}


def marks_of(pages: Sequence[ReadPage], tasks: Sequence[str], settled: Sequence[SettledFrame] = ()) -> list[tuple[MarkEvidence, FoundMark]]:
    """The marks of one person with the places they stand at, in reading order (settled tasks included).

    Args:
        pages: The person's read pages in order.
        tasks: The exam's task codes in order.
        settled: Frames of this person the teacher has decided, on any page.
    """
    evidence, fixed = _with_settled(pages, TaskOrder(tasks), settled)
    return [(evidence[mark.index], mark) for mark in find_marks(evidence, tasks, fixed)]


def suggest_zuschnitt(pages: Sequence[ReadPage], tasks: Sequence[str], settled: Sequence[SettledFrame] = ()) -> list[SuggestedRegion]:
    """Frames for all read pages of one person except where a settled one lies; arguments as in `marks_of`."""
    by_number = {frame.page: ReadPage(frame.page, 0.0, 0.0, (), 0.0, ()) for frame in settled} | {page.number: page for page in pages}
    marks: dict[int, list[PlacedMark]] = {number: [] for number in by_number}
    for place, mark in marks_of(pages, tasks, settled):
        marks[place.page].append(PlacedMark(place.y, mark.code, mark.certainty))
    written = [
        WrittenPage(number, page.width, page.height, page.writing, page.size, marks[number]) for number, page in sorted(by_number.items())
    ]
    return [
        region
        for region in suggest_regions(written, tasks)
        if not any(frame.page == region.page and _overlap(frame.box, region.box) > 0.5 for frame in settled)
    ]


def renewed(suggestion: SuggestedRegion, now: Sequence[SuggestedRegion]) -> SuggestedRegion:
    """``suggestion`` with the text its place gets in ``now`` (derived again with more settled frames); the frame itself stays."""
    same_place = [region for region in now if region.page == suggestion.page and _overlap(region.box, suggestion.box) > 0.5]
    if not same_place:
        return suggestion
    best = max(same_place, key=lambda region: _overlap(region.box, suggestion.box))
    return replace(suggestion, text=best.text, certainty=best.certainty)
