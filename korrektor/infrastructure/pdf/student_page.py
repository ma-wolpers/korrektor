"""The one access from a place in the exam to the real page of a student's PDF.

Exam data and views count *places* (`StudentExam`: ``page_number`` is the same for
all persons, a page missing in the scan leaves its place empty). A PDF only knows
its own pages. Every view and the mark writer come through `student_page`, so the
translation exists once; `tests/test_no_raw_student_page.py` guards it.

Not for the Scan-Werkstatt and the PDF import: they work on the PDF's own pages.
"""

from __future__ import annotations

import fitz

from korrektor.core.domain.models import StudentExam


def student_page(document: fitz.Document, student: StudentExam, page_number: int) -> fitz.Page:
    """The page of ``student`` at place ``page_number`` in their open PDF ``document``.

    Raises:
        ValueError: the place is missing in the scan, does not exist, or the PDF on
            disk has fewer pages than the exam data say (text for the user).
    """
    pdf_page = student.pdf_page(page_number)
    if pdf_page > document.page_count:
        raise ValueError(f"{student.pdf_filename} hat nur {document.page_count} Seiten (Seite {page_number} nicht gefunden)")
    return document.load_page(pdf_page - 1)
