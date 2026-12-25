"""`PdfMarkStateRepository`: what was last written into each working PDF, and which PDFs are pending."""

from __future__ import annotations

import json
import os
from pathlib import Path

import fitz

from korrektor.core.domain.models import PdfAnnotation, StudentExam
from korrektor.core.domain.pdf_mark_fingerprint import PdfMarks
from korrektor.infrastructure.pdf.mark_writeback import pdf_has_marker_stamps, write_marks_into_pdf
from korrektor.infrastructure.repositories.pdf_mark_state_repository import STATE_FILENAME, PdfMarkStateRepository


def _pdf(path: Path) -> Path:
    document = fitz.open()
    document.new_page(width=200, height=300)
    document.save(path)
    document.close()
    return path


def test_a_recorded_pdf_is_pending_again_only_when_its_fingerprint_or_file_changes(tmp_path: Path) -> None:
    repo = PdfMarkStateRepository()
    pdf = _pdf(tmp_path / "Alice.pdf")
    repo.record(tmp_path, {"Alice.pdf": ("fp-1", ["outside-1"])})

    assert repo.pending(tmp_path, {"Alice.pdf": PdfMarks("fp-1", 2)}) == []
    assert repo.pending(tmp_path, {"Alice.pdf": PdfMarks("fp-2", 2)}) == ["Alice.pdf"]
    assert repo.outside_ids(tmp_path) == {"outside-1"}

    stat = pdf.stat()
    os.utime(pdf, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))  # e.g. Scan-Werkstatt saved it
    assert repo.pending(tmp_path, {"Alice.pdf": PdfMarks("fp-1", 2)}) == ["Alice.pdf"]


def test_an_unknown_pdf_without_marks_and_stamps_is_recorded_without_a_rewrite(tmp_path: Path) -> None:
    repo = PdfMarkStateRepository()
    pdf = _pdf(tmp_path / "Bob.pdf")
    before = pdf.stat().st_mtime_ns

    assert repo.pending(tmp_path, {"Bob.pdf": PdfMarks("fp-empty", 0)}) == []
    assert pdf.stat().st_mtime_ns == before
    assert repo.load(tmp_path)["Bob.pdf"].fingerprint == "fp-empty"


def test_an_unknown_pdf_with_old_stamps_or_with_marks_is_pending(tmp_path: Path) -> None:
    """Old stamps (written before the state file existed) must be removed; new marks must be burnt in."""
    repo = PdfMarkStateRepository()
    stamped = _pdf(tmp_path / "Old.pdf")
    mark = PdfAnnotation("m", "Old.pdf", 1, "text", "8", "#d62828", 10.0, 10.0, page_level=True)
    assert write_marks_into_pdf(stamped, StudentExam("old", "Old", "Old.pdf", 1), [mark], {}) == []
    assert pdf_has_marker_stamps(stamped)
    _pdf(tmp_path / "New.pdf")

    wanted = {"Old.pdf": PdfMarks("fp-empty", 0), "New.pdf": PdfMarks("fp-new", 1), "Gone.pdf": PdfMarks("fp", 1)}
    assert repo.pending(tmp_path, wanted) == ["Old.pdf", "New.pdf"]


def test_an_unreadable_state_file_counts_as_nothing_written(tmp_path: Path) -> None:
    (tmp_path / STATE_FILENAME).write_text("{kaputt", encoding="utf-8")
    assert PdfMarkStateRepository().load(tmp_path) == {}
    (tmp_path / STATE_FILENAME).write_text(json.dumps({"pdfs": {"A.pdf": {"fingerprint": "x"}}}), encoding="utf-8")
    assert PdfMarkStateRepository().load(tmp_path) == {}
