"""Where in an exam an undo step was made (pure): what it is called there and what has to be shown.

Undo reaches changes that are not on the screen: the page of another person, another task,
even another exam. So a step made in the correction remembers its place, and undoing it can
name the place and go there.

A place holds ids only, never finished texts: a person renamed since must appear in the history
under the new name (`StepPlace.text` asks the exam as it is now).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from korrektor.core.domain.models import ExamProject, PdfAnnotation

_MAX_NAMED_TASKS = 3
"""More tasks than this are counted instead of listed; the text stands in a menu line."""


@dataclass(frozen=True, slots=True)
class StepPlace:
    """The persons, tasks and marks one change of the correction touched."""

    exam_id: str
    student_ids: tuple[str, ...]
    task_codes: tuple[str, ...] = ()
    """Tasks the change was made in; empty for marks that belong to a page and not to a task."""
    marks: tuple[PdfAnnotation, ...] = ()
    """The marks it touched, as they were after it, or before it if it deleted them.
    The exam may hold a newer state of the same mark (look it up by ``annotation_id``)."""

    @classmethod
    def of_marks(cls, exam: ExamProject, before: Mapping[str, Any], after: Mapping[str, Any]) -> StepPlace:
        """The place of a change of marks: whatever differs between two snapshots of ``exam`` (`ExamProject.to_dict`).

        Derived instead of passed in, so no caller can forget a member of a sync group
        or name a mark that did not change.
        """
        old, new = ({raw["annotation_id"]: raw for raw in payload["pdf_annotations"]} for payload in (before, after))
        changed = [new.get(key) or old[key] for key in {**new, **old} if old.get(key) != new.get(key)]
        marks = tuple(PdfAnnotation.from_dict(raw) for raw in changed)
        pdfs = {mark.student_pdf for mark in marks}
        return cls(
            exam_id=exam.exam_id,
            student_ids=tuple(student.student_id for student in exam.students if student.pdf_filename in pdfs),
            task_codes=tuple(dict.fromkeys(mark.task_code for mark in marks if mark.task_code)),
            marks=marks,
        )

    @property
    def result_pages(self) -> tuple[int, ...]:
        """Pages with Seitenmarken, which only Korrektur-Schritt 2 shows; empty if the change belongs to Schritt 1."""
        return tuple(dict.fromkeys(mark.page_number for mark in self.marks if mark.page_level))

    def visible_under(self, exam: ExamProject) -> set[str]:
        """Every task whose view shows the change: its own, and all that share a Bereich with one of the marks."""
        regions = {mark.region_id for mark in self.marks if mark.region_id}
        return set(self.task_codes).union(*(region.task_codes for region in exam.regions if region.region_id in regions))

    def text(self, exam: ExamProject) -> str:
        """Short German name with the names of today, e.g. "Anna, 1A", "28 Personen, Seite 2"; "" if there is nothing to name."""
        names = [student.display_name for student in exam.students if student.student_id in self.student_ids]
        who = names[0] if len(names) == 1 == len(self.student_ids) else ""
        if not who and self.student_ids:
            who = f"{len(self.student_ids)} {'Person' if len(self.student_ids) == 1 else 'Personen'}"
        return ", ".join(part for part in (who, self._where()) if part)

    def _where(self) -> str:
        """The tasks, or the pages if no task is known."""
        if len(self.task_codes) > _MAX_NAMED_TASKS:
            return f"{len(self.task_codes)} Aufgaben"
        if self.task_codes:
            return ", ".join(self.task_codes)
        pages = sorted({mark.page_number for mark in self.marks})
        return f"Seite {', '.join(map(str, pages))}" if pages else ""
