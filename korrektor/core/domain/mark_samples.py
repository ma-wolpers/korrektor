"""Learn how marks are written from regions the teacher has saved: which place on the page is the region's mark? (pure)

Older regions often hold only the solution, with the mark to the left of the
frame or just above it, or there is none at all. So the mark is looked for in
and around the beginning of the frame, and only a place that already looks like
*this* task is taken. Everything else is skipped, never guessed (decision of
the user, 2026-12-26). If only "c)" is written there, it is learned as "c", not
as "2c".
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass

from korrektor.core.domain.mark_sequence import MarkEvidence, Written, written_form
from korrektor.core.domain.mark_suggestions import ReadPage, SettledFrame

_ABOVE = 1.5
_BELOW = 3.5
"""Where the middle of the mark may be, measured from the upper edge of the frame in writing sizes."""

_LEAST_ODDS = 0.0
"""How clearly the place must look like the mark (logarithm of the odds against "no mark"). On the practice pages 187 of
233 frames then teach the right mark and 7 a wrong one; for narrow frames without their mark 169 of 197 and 6."""


@dataclass(frozen=True)
class MarkSample:
    """One learned mark: a picture of the start of the line and what is written there.

    The picture itself is kept, so what was learned outlives a new model;
    ``features`` are what the model named ``model`` sees in it. ``page`` tells
    only which samples belong together (`page_key`), not whose they are.
    """

    page: str
    written: Written
    strip: bytes
    features: bytes
    model: str


def page_key(exam_id: str, pdf_filename: str, page_number: int) -> str:
    """Anonymous name of a page: samples of a page read again replace the old ones."""
    return hashlib.sha256(f"{exam_id}\n{pdf_filename}\n{page_number}".encode()).hexdigest()[:24]


def _possible_forms(codes: Sequence[str]) -> list[Written]:
    """What may stand at the beginning of a region with ``codes``: the first task, its letter or its number alone."""
    number, letter = written_form(codes[0])
    if not number:
        return []
    return [(number, letter), (0, letter), (number, "")] if letter else [(number, "")]


def marks_to_learn(page: ReadPage, frames: Sequence[SettledFrame]) -> list[tuple[int, Written]]:
    """For every saved frame of ``page`` with a recognisable mark: index of the place in ``page.evidence`` and what is written there."""
    result: dict[int, Written] = {}
    for frame in frames:
        left, top, right, _bottom = frame.box
        others = [other.box for other in frames if other is not frame]

        def belongs(place: MarkEvidence) -> bool:
            """Near the beginning of this frame and not inside another one?"""
            near = -_ABOVE * page.size <= place.y - top <= _BELOW * page.size and place.x <= (left + right) / 2
            return near and not any(box[0] <= place.x <= box[2] and box[1] <= place.y <= box[3] for box in others)

        looks = [
            (place.odds[form], index, form)
            for index, place in enumerate(page.evidence)
            if index not in result and belongs(place)
            for form in _possible_forms(frame.codes)
            if form in place.odds
        ]
        if looks and max(looks)[0] >= _LEAST_ODDS:
            _odds, index, form = max(looks)
            result[index] = form
    return sorted(result.items())
