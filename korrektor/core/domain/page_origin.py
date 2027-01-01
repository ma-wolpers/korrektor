"""Which pages of a submission are new since the last Nachscan - the one rule for display, protection and deletion proposals.

A page is *new* if it came later (`StudentExam.added_pages`: with the last Nachscan, or from another
person's Abgabe in the Scan-Werkstatt) and
carries no correction mark yet. All others are *old*: they were there before, or
the teacher has already corrected them. So a page of an earlier Nachscan that was
corrected meanwhile is protected like any other, without anyone maintaining a state.

The Korrektur asks a second question: which *tasks* of a person are still to be looked at because
their page came later (`new_task_regions`)? Several tasks share a page, so there the first
mark on the page is not the end of it. Both answers follow from the same fact, `added_pages`.

Everything here is in places of the exam (`StudentExam`).
"""

from __future__ import annotations

from collections.abc import Mapping

from korrektor.core.domain.models import ExamProject, StudentExam
from korrektor.core.domain.task_regions import regions_for_task


def marked_places(exam: ExamProject, student: StudentExam) -> frozenset[int]:
    """Places of ``student`` with at least one correction mark."""
    return frozenset(mark.page_number for mark in exam.pdf_annotations if mark.student_pdf == student.pdf_filename)


def bound_places(exam: ExamProject, student: StudentExam) -> frozenset[int]:
    """Places of ``student`` with a mark in a shared Bereich (Superseiten-Bereich): such a page cannot leave its place without losing the mark."""
    shared = {region.region_id for region in exam.regions if not region.student_pdf}
    return frozenset(
        mark.page_number
        for mark in exam.pdf_annotations
        if mark.student_pdf == student.pdf_filename and not mark.page_level and (mark.region_id in shared or not mark.region_id)
    )


def new_places(exam: ExamProject, student: StudentExam) -> frozenset[int]:
    """Places of ``student`` whose page is new (see module docstring); empty as long as nothing was added."""
    return frozenset(student.added_pages) - marked_places(exam, student) if student.added_pages else frozenset()


def pdf_pages(student: StudentExam, places: frozenset[int]) -> frozenset[int]:
    """``places`` of ``student`` as page numbers of the PDF, which the Scan-Werkstatt counts in; places without a page are left out."""
    return frozenset(student.pdf_page(place) for place in places if student.has_page(place))


def new_task_regions(exam: ExamProject, scores: Mapping[str, Mapping[str, float]]) -> dict[tuple[str, str], frozenset[str]]:
    """``{(student_id, task code): region ids}`` of all Bereiche on pages from a Nachscan whose task is not evaluated yet.

    Evaluated means: a mark of this task, points, ticks or "Fertig" (user decision
    2027-01-01). A task that also lies on an old page may have got its points and "Fertig" before
    the new page came; they say nothing about it then, and its new Bereich stays new
    until a mark of the task stands on that page. GRENZE: without such a mark it stays new for good.

    Args:
        exam: The exam.
        scores: ``{student_id: {task code: points}}`` of the score file.
    """
    later = [student for student in exam.students if student.added_pages]
    if not later:
        return {}
    marked = {(mark.student_pdf, mark.task_code, mark.page_number) for mark in exam.pdf_annotations if mark.task_code}
    finished = {(item.student_id, item.task_code) for item in exam.person_task_completions if item.is_finished}
    result = {}
    for student in later:
        known = {code.strip().upper() for code in scores.get(student.student_id, {})} | set(exam.expectation_ticks.get(student.student_id, {}))
        for task in exam.tasks:
            regions = regions_for_task(exam, task.code, student)
            new = [region for region in regions if region.page_number in student.added_pages]
            unmarked = frozenset(region.region_id for region in new if (student.pdf_filename, task.code, region.page_number) not in marked)
            if len(new) == len(regions) and (len(unmarked) < len(new) or task.code in known or (student.student_id, task.code) in finished):
                continue
            if unmarked:
                result[(student.student_id, task.code)] = unmarked
    return result
