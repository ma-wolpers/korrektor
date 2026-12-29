"""Which texts of this exam to offer for a place on the page, while one is written and as ready ones (pure).

The only source are the texts that already stand on the pages of this exam: nothing is stored a
second time, and the private comments of the correction never appear here. The same remark is
mostly needed again for the same task in somebody else's work, so those texts come first.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import IntEnum

from korrektor.core.domain.model_students import PdfAnnotation


@dataclass(frozen=True)
class TextPlace:
    """Where a text is to stand.

    Attributes:
        task_code: The task it belongs to; empty on a page (Schritt 2).
        student_pdf: The work it stands in.
        page_level: It is on the page as a whole (Schritt 2), which counts as a task of its own.
        writing: The mark being written there, if one is: it is not offered to itself.
    """

    task_code: str
    student_pdf: str
    page_level: bool = False
    writing: PdfAnnotation | None = None

    @classmethod
    def of(cls, mark: PdfAnnotation) -> TextPlace:
        """The place of a mark that is being written."""
        return cls(mark.task_code, mark.student_pdf, mark.page_level, mark)


class _Origin(IntEnum):
    """Where a text was written, seen from the place it is to stand; the order is that of the list."""

    SAME_TASK = 0
    SAME_WORK = 1
    OTHER_TASK = 2


def _origin(mark: PdfAnnotation, place: TextPlace) -> _Origin:
    """Where ``mark`` stands seen from ``place``."""
    if (mark.task_code, mark.page_level) != (place.task_code, place.page_level):
        return _Origin.OTHER_TASK
    return _Origin.SAME_WORK if mark.student_pdf == place.student_pdf else _Origin.SAME_TASK


def _is_same_text(mark: PdfAnnotation, writing: PdfAnnotation | None) -> bool:
    """Whether ``mark`` is the text being written itself, or its copy in another work (pressed through)."""
    if writing is None:
        return False
    return mark.annotation_id == writing.annotation_id or bool(mark.sync_group_id and mark.sync_group_id == writing.sync_group_id)


def suggested_texts(marks: Iterable[PdfAnnotation], place: TextPlace, typed: str, student_pdfs: Collection[str]) -> list[str]:
    """Texts of this exam that fit what is typed so far, the most useful first.

    The order: texts for the same task in other works, then for the same task in this work, then
    for other tasks; within each the frequent ones first, and among equals the one written last.
    A text stands in the list once, at its best place.

    Args:
        marks: ``exam.pdf_annotations``. Only typed texts count (`PdfAnnotation.is_free_text`): an
            inserted value follows the points and would be wrong elsewhere.
        place: Where the text is to stand.
        typed: What is typed so far (nothing yet: every text fits). A text fits if it contains that at the beginning of a word,
            in capital letters or not; a text typed completely is not suggested any more.
        student_pdfs: PDF names of ``exam.students``; marks of removed persons do not count.
    """
    wanted = " ".join(typed.split()).casefold()
    fits = re.compile(rf"(?<!\w){re.escape(wanted)}")
    uses: dict[str, dict[_Origin, set[str]]] = {}
    last: dict[str, int] = {}
    for position, mark in enumerate(marks):
        if not mark.is_free_text or mark.student_pdf not in student_pdfs or _is_same_text(mark, place.writing):
            continue
        text = " ".join(mark.content.split()).casefold()
        if not text or text == wanted or not fits.search(text):
            continue
        # one press-through is one decision, no matter how many works it reached
        uses.setdefault(mark.content, {}).setdefault(_origin(mark, place), set()).add(mark.sync_group_id or mark.annotation_id)
        last[mark.content] = position

    def rank(content: str) -> tuple[int, int, int]:
        """Sort key, smallest first: best origin, most uses there, written last."""
        origin = min(uses[content])
        return origin, -len(uses[content][origin]), -last[content]

    return sorted(uses, key=rank)
