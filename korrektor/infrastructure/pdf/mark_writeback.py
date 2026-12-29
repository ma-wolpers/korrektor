"""Write a student's correction marks into the working PDF - the one write path.

Used by "PDFs jetzt schreiben", the background writer and the batch export
(`main_window_pdf_mark_sync.py`). Earlier Korrektor stamps are removed from
every page first, so a rewrite replaces them; marks outside their bounds
(`mark_is_inside`: region box, the page for a Seitenmarke, or a page the scan
does not have) are not burnt in and are returned for the caller to report.
The file is replaced atomically (`rewrite_pdf_atomically`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path

import fitz

from korrektor.core.domain.mark_bounds import RegionBox, mark_is_inside
from korrektor.core.domain.mark_order import bottom_to_top
from korrektor.core.domain.models import PdfAnnotation, StudentExam
from korrektor.infrastructure.pdf.mark_stamps import MARKER_SUBJECT_PREFIX, add_mark_stamp, remove_marker_stamps
from korrektor.infrastructure.pdf.pdf_document_writer import rewrite_pdf_atomically
from korrektor.infrastructure.pdf.pdf_io import open_pdf
from korrektor.infrastructure.pdf.student_page import student_page


def write_marks_into_pdf(
    pdf_path: Path, student: StudentExam, annotations: Sequence[PdfAnnotation], templates: Mapping[str, RegionBox]
) -> list[PdfAnnotation]:
    """Replace the Korrektor stamps of ``pdf_path`` by ``annotations``; return the marks left out (outside).

    ``student`` owns the PDF: marks are stored per place in the exam, `student_page`
    finds the PDF page for it.

    Raises:
        Exception: whatever opening, stamping or the atomic replace raises
            (e.g. the file is open in another program) - the file is then unchanged.
    """
    outside: list[PdfAnnotation] = []

    def _mutate(document: fitz.Document) -> None:
        outside.clear()
        for page_index in range(document.page_count):
            remove_marker_stamps(document.load_page(page_index))
        for annotation in bottom_to_top(annotations):
            try:
                page = student_page(document, student, annotation.page_number)
            except ValueError:
                outside.append(annotation)
                continue
            if not mark_is_inside(annotation, templates, tuple(page.rect)):
                outside.append(annotation)
                continue
            add_mark_stamp(page, annotation)

    rewrite_pdf_atomically(pdf_path, _mutate)
    return list(outside)


def pdf_has_marker_stamps(pdf_path: Path) -> bool:
    """True if any page of ``pdf_path`` carries a Korrektor stamp (read only; e.g. written before stamps were tracked)."""
    with open_pdf(pdf_path) as document:
        for page in document:
            for annot in page.annots() or []:
                if str((annot.info or {}).get("subject", "")).startswith(MARKER_SUBJECT_PREFIX):
                    return True
    return False
