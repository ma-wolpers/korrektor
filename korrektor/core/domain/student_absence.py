"""What one person cannot be marked on because pages of their scan are missing (pure).

`student_absence` collects it once per person; the Auswertung
(`student_result.compute_student_result`), the inserted values (`live_text`)
and the Supersymbol sums read it from there, so a missing task never counts in
one place and is left out in another.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from korrektor.core.domain.models import ExamProject, StudentExam
from korrektor.core.domain.page_coverage import open_pages
from korrektor.core.domain.task_regions import absent_tasks


@dataclass(frozen=True)
class StudentAbsence:
    """Tasks a person does not have, and what is known about their pages.

    ``tasks``: codes that count neither for the points nor for the maximum
    (`absent_tasks`). ``pages_missing``: the scan lacks at least one page.
    ``pages_open``: a page of theirs is still neither assigned to a task nor
    "ohne Bewertung" - an absent task may just not be cut out yet, so nothing
    is computed without it (`undecided`).
    """

    tasks: frozenset[str] = frozenset()
    pages_missing: bool = False
    pages_open: bool = False

    def undecided(self, codes: list[str]) -> bool:
        """True if one of ``codes`` seems absent although it may be on a page nobody has assigned yet."""
        return self.pages_open and not self.tasks.isdisjoint(codes)


NOTHING_ABSENT = StudentAbsence()
"""A person who has every task."""


def student_absence(exam: ExamProject, student: StudentExam, scores_by_task: Mapping[str, float]) -> StudentAbsence:
    """`StudentAbsence` of one person; ``scores_by_task`` are their recorded points."""
    tasks = frozenset(absent_tasks(exam, student, scores_by_task))
    pages_open = bool(tasks) and any(pdf == student.pdf_filename for pdf, _page in open_pages(exam))
    return StudentAbsence(tasks, bool(student.missing_pages), pages_open)
