"""Which pages of a submission are new since the last Nachscan - the one rule for display, protection and deletion proposals.

A page is *new* if it came with the last Nachscan (`StudentExam.added_pages`) and
carries no correction mark yet. All others are *old*: they were there before, or
the teacher has already corrected them. So a page of an earlier Nachscan that was
corrected meanwhile is protected like any other, without anyone maintaining a state.

Everything here is in places of the exam (`StudentExam`).
"""

from __future__ import annotations

from korrektor.core.domain.models import ExamProject, StudentExam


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
