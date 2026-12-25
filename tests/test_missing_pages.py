"""Pages missing in a scan: places vs. PDF pages (`StudentExam`), the page access and the mark writer (synthetic PDFs)."""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest

from korrektor.core.domain.models import PdfAnnotation, StudentExam
from korrektor.core.domain.pdf_mark_fingerprint import marks_fingerprint
from korrektor.infrastructure.pdf.mark_stamps import MARKER_SUBJECT_PREFIX
from korrektor.infrastructure.pdf.mark_writeback import write_marks_into_pdf
from korrektor.infrastructure.pdf.student_page import student_page


def _student(real: int, *missing: int) -> StudentExam:
    return StudentExam("anna", "Anna", "Anna.pdf", real, missing_pages=missing)


def _pdf(path: Path, pages: int) -> Path:
    """PDF whose page k carries the text ``PDF-k``."""
    document = fitz.open()
    for number in range(1, pages + 1):
        document.new_page().insert_text((72, 72), f"PDF-{number}")
    document.save(path)
    document.close()
    return path


@pytest.mark.parametrize(
    ("missing", "places", "pages"),
    [((), 3, [1, 2, 3]), ((1,), 4, [2, 3, 4]), ((2,), 4, [1, 3, 4]), ((4,), 4, [1, 2, 3]), ((1, 3, 6), 6, [2, 4, 5])],
)
def test_places_are_real_plus_missing_pages(missing, places, pages):
    student = _student(3, *missing)
    assert (student.place_count, student.pages()) == (places, pages)
    assert [student.pdf_page(page) for page in pages] == [1, 2, 3]
    assert [page for page in range(-1, places + 3) if student.has_page(page)] == pages


def test_a_missing_or_unknown_place_has_no_pdf_page_and_says_why():
    student = _student(2, 2)
    with pytest.raises(ValueError, match="Anna: Seite 2 fehlt im Scan"):
        student.pdf_page(2)
    with pytest.raises(ValueError, match="Anna hat keine Seite 4"):
        student.pdf_page(4)


@pytest.mark.parametrize(
    ("asked", "direction", "shown"),
    [(2, 1, 4), (3, -1, 1), (4, 1, 4), (0, -1, 1), (6, 1, 5), (5, 1, 5), (9, -1, 5)],
)
def test_turning_pages_passes_over_missing_ones_and_keeps_the_ends(asked, direction, shown):
    assert _student(3, 2, 3, 6).nearest_page(asked, direction) == shown  # pages 1, 4, 5
    assert _student(0).nearest_page(asked, direction) == 1


def test_student_page_opens_the_page_at_the_place(tmp_path):
    with fitz.open(_pdf(tmp_path / "Anna.pdf", 2)) as document:
        assert "PDF-2" in student_page(document, _student(2, 2), 3).get_text()
        with pytest.raises(ValueError, match="fehlt im Scan"):
            student_page(document, _student(2, 2), 2)
        with pytest.raises(ValueError, match="hat nur 2 Seiten"):  # file on disk is shorter than the exam says
            student_page(document, _student(3), 3)


def test_marks_are_written_on_the_real_page_and_marks_on_a_missing_page_are_reported(tmp_path):
    pdf = _pdf(tmp_path / "Anna.pdf", 2)
    marks = [PdfAnnotation(f"m{page}", "Anna.pdf", page, "symbol", "✓", "#d62828", 100, 100, page_level=True) for page in (2, 3)]

    outside = write_marks_into_pdf(pdf, _student(2, 2), marks, {})

    assert [mark.annotation_id for mark in outside] == ["m2"]
    with fitz.open(pdf) as document:
        stamped = [
            page.number + 1 for page in document
            if any(str((annot.info or {}).get("subject", "")).startswith(MARKER_SUBJECT_PREFIX) for annot in page.annots() or [])
        ]
    assert stamped == [2]


def test_the_fingerprint_follows_the_missing_pages_and_is_unchanged_without_any():
    assert marks_fingerprint([], [], ()) == marks_fingerprint([], [])
    assert marks_fingerprint([], [], (2,)) != marks_fingerprint([], [])
