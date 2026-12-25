"""Real-file regression test for `_save_correction_annotations_to_pdfs`.

No test previously exercised the actual PDF-write path of this method
(only `_estimate_annotation_rect`'s pure geometry was covered) - this
verifies the behavior end-to-end through a real `MainWindow` against a
real PDF file, both to guard the existing feature and to confirm its
recent refactor onto `rewrite_pdf_atomically` preserves exact behavior
(burns in annotations, re-running replaces old KORREKTOR_MARKER
annotations instead of duplicating them, and the file is genuinely
writable a second time right afterwards - no stale open handle left).

Uses the session-wide `korrektor_window` fixture (`conftest.py`): creating
a second real `Tk()` interpreter next to it was intermittently flaky on
this Windows setup ("tk wasn't installed properly" / init.tcl), the same
root cause as the bw-gui session-scoped-root fix. All three checks live in
one test function against one shared setup.
"""

from __future__ import annotations

import os
from dataclasses import replace
from pathlib import Path

import fitz
import pytest

from korrektor.adapters.gui import ui_intent_controller as uic_module
from korrektor.core.domain.models import (
    ExamProject,
    PdfAnnotation,
    RegionAssignment,
    RegionBox,
    StudentExam,
    TaskDefinition,
    utc_now_iso,
)


@pytest.fixture(autouse=True)
def _no_real_dialogs(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(uic_module.messagebox, "showerror", lambda *args, **kwargs: None)
    monkeypatch.setattr(uic_module.messagebox, "showinfo", lambda *args, **kwargs: None)


def _build_student_pdf(path: Path) -> None:
    document = fitz.open()
    document.new_page(width=200, height=300)
    document.save(path)
    document.close()


def test_save_correction_annotations_to_pdfs_real_file_roundtrip(tmp_path: Path, korrektor_window) -> None:
    exam_folder = tmp_path / "exam"
    exam_folder.mkdir()
    pdf_path = exam_folder / "Alice.pdf"
    _build_student_pdf(pdf_path)

    window = korrektor_window
    deps = window.deps

    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-1",
        exam_name="Mathe",
        folder_path=str(exam_folder),
        created_at=now,
        updated_at=now,
        standard_page_count=1,
        students=[StudentExam(student_id="alice", display_name="Alice", pdf_filename="Alice.pdf", pdf_page_count=1)],
        regions=[
            RegionAssignment(
                region_id="r-a",
                student_pdf="",
                page_number=1,
                box=RegionBox(0, 0, 100, 100),
                task_codes=["1A"],
                assigned_area_codes=["A"],
                is_read_complete=True,
            ),
        ],
        tasks=[TaskDefinition(code="1A", name="1A", max_points=10.0)],
        pdf_annotations=[
            PdfAnnotation(
                annotation_id="anno-1",
                student_pdf="Alice.pdf",
                page_number=1,
                annotation_type="text",
                content="8",
                color_hex="#d62828",
                x=10.0,
                y=10.0,
                task_code="1A",
                region_id="r-a",
                font_size=14.0,
                rotation_deg=0.0,
            ),
        ],
    )
    deps.exam_repository.save_exam(exam)
    window._current_exam = exam
    try:
        _run_checks(window, pdf_path)
    finally:
        window._current_exam = None
        window.invalidate_doc_cache(["Alice.pdf"])


def _run_checks(window, pdf_path: Path) -> None:

    # --- 1. Burns in the marker annotation. ---
    window._save_correction_annotations_to_pdfs()

    document = fitz.open(pdf_path)
    try:
        page = document.load_page(0)
        subjects = [str((annot.info or {}).get("subject", "")) for annot in (page.annots() or [])]
    finally:
        document.close()
    assert any(subject == "KORREKTOR_MARKER:anno-1" for subject in subjects)

    # --- 2a. Nothing changed: re-running leaves the file untouched (fingerprint + mtime match). ---
    written_at = pdf_path.stat().st_mtime_ns
    window._save_correction_annotations_to_pdfs()
    assert pdf_path.stat().st_mtime_ns == written_at
    assert window._status_var.get() == "Alle PDFs sind aktuell"

    # --- 2b. A moved mark: the rewrite replaces the marker annotation instead of duplicating it. ---
    window._current_exam = replace(
        window._current_exam, pdf_annotations=[replace(item, x=20.0) for item in window._current_exam.pdf_annotations]
    )
    window._save_correction_annotations_to_pdfs()
    assert pdf_path.stat().st_mtime_ns != written_at

    document = fitz.open(pdf_path)
    try:
        page = document.load_page(0)
        marker_annots = [
            annot for annot in (page.annots() or []) if str((annot.info or {}).get("subject", "")).startswith("KORREKTOR_MARKER:")
        ]
    finally:
        document.close()
    assert len(marker_annots) == 1

    # --- 3. Windows-relevant: no stale open fitz.Document handle remains afterwards -
    #        a plain os.replace-based rewrite of the same path must succeed right away.
    temp_path = pdf_path.with_suffix(".check.pdf")
    check_document = fitz.open()
    check_document.new_page(width=200, height=300)
    check_document.save(temp_path)
    check_document.close()
    os.replace(temp_path, pdf_path)

    assert pdf_path.exists()


@pytest.mark.parametrize("answer", [True, False])
def test_marks_outside_their_region_are_named_and_deleted_on_request(tmp_path: Path, korrektor_window, monkeypatch, answer) -> None:
    """The hint names person, page, sub-task and symbol; "Ja" deletes them (one undo step), "Nein" keeps them."""
    from korrektor.adapters.gui import dialog_services
    from korrektor.core.domain.mark_symbols import SYMBOL_BY_KEY

    exam_folder = tmp_path / "exam"
    exam_folder.mkdir()
    pdf_path = exam_folder / "Alice.pdf"
    _build_student_pdf(pdf_path)
    window = korrektor_window
    heart = SYMBOL_BY_KEY["heart"]
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-outside", exam_name="Mathe", folder_path=str(exam_folder), created_at=now, updated_at=now,
        standard_page_count=1,
        students=[StudentExam(student_id="alice", display_name="Alice", pdf_filename="Alice.pdf", pdf_page_count=1)],
        regions=[RegionAssignment("r-a", "", 1, RegionBox(0, 0, 100, 100), ["1A"], ["A"], is_read_complete=True)],
        tasks=[TaskDefinition(code="1A", name="1A", max_points=10.0)],
        pdf_annotations=[
            PdfAnnotation("inside", "Alice.pdf", 1, "symbol", heart.content, "#d62828", 10.0, 10.0, task_code="1A", region_id="r-a"),
            PdfAnnotation("outside", "Alice.pdf", 1, "symbol", heart.content, "#d62828", 150.0, 150.0, task_code="1A", region_id="r-a"),
        ],
    )
    window.deps.exam_repository.save_exam(exam)
    window._current_exam = exam
    asked: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "askyesno", lambda title, text, **_: asked.append(text) or answer)
    try:
        window._save_correction_annotations_to_pdfs()
        remaining = [item.annotation_id for item in window._current_exam.pdf_annotations]
    finally:
        window._current_exam = None
        window.invalidate_doc_cache(["Alice.pdf"])

    assert len(asked) == 1
    assert f"Alice, S. 1, Aufgabe 1A: {heart.label}" in asked[0] and "outside" not in asked[0]
    assert "Markierung löschen?" in asked[0]
    if answer:
        assert remaining == ["inside"]
        assert window._controller.undo() is True
    else:
        assert remaining == ["inside", "outside"]


def test_page_marks_are_burnt_in_anywhere_on_their_page(tmp_path: Path, korrektor_window, monkeypatch) -> None:
    """A Seitenmarke (Korrektur-Schritt 2) is exported outside every region and on a page without a region.

    Regression: a grade navigated to another page, or placed beside the region,
    used to be skipped silently because it was bound to the region.
    """
    from korrektor.adapters.gui import main_window_correction_markers_export as export_module
    from korrektor.infrastructure.pdf import mark_writeback as writeback_module
    from korrektor.core.domain.models import LiveValue

    exam_folder = tmp_path / "exam"
    exam_folder.mkdir()
    document = fitz.open()
    document.new_page(width=200, height=300)
    document.new_page(width=200, height=300)
    document.save(exam_folder / "Alice.pdf")
    document.close()
    window = korrektor_window
    now = utc_now_iso()
    grade = LiveValue("percent")
    exam = ExamProject(
        exam_id="exam-page-marks", exam_name="Mathe", folder_path=str(exam_folder), created_at=now, updated_at=now,
        standard_page_count=2,
        students=[StudentExam(student_id="alice", display_name="Alice", pdf_filename="Alice.pdf", pdf_page_count=2)],
        regions=[RegionAssignment("r-a", "", 1, RegionBox(0, 0, 100, 100), ["1A"], ["A"], is_read_complete=True)],
        tasks=[TaskDefinition(code="1A", name="1A", max_points=10.0)],
        pdf_annotations=[
            PdfAnnotation("beside", "Alice.pdf", 1, "text", "?", "#d62828", 150.0, 250.0, live_value=grade, page_level=True),
            PdfAnnotation("page-2", "Alice.pdf", 2, "text", "?", "#d62828", 20.0, 20.0, live_value=grade, page_level=True),
        ],
    )
    window.deps.exam_repository.save_exam(exam)
    window.deps.score_repository.save_score(exam=exam, student_id="alice", task_code="1A", points=7.5, max_points=10.0)
    stamped: list[tuple[int, str]] = []
    monkeypatch.setattr(writeback_module, "add_mark_stamp", lambda page, annotation: stamped.append((page.number, annotation.content)))
    monkeypatch.setattr(export_module.messagebox, "askyesno", lambda *a, **k: pytest.fail("no mark may count as outside"))
    window._current_exam = exam
    try:
        window._save_correction_annotations_to_pdfs()
    finally:
        window._current_exam = None
        window.invalidate_doc_cache(["Alice.pdf"])

    assert sorted(stamped) == [(0, "75 %"), (1, "75 %")]


def test_overwriting_pdfs_burns_in_the_current_points_of_a_superposition(tmp_path: Path, korrektor_window, monkeypatch) -> None:
    """Points changed after "Punkte einfügen": the PDF gets the new value; a value missing now keeps the last one, with a hint."""
    from korrektor.adapters.gui import main_window_correction_markers_export as export_module
    from korrektor.infrastructure.pdf import mark_writeback as writeback_module
    from korrektor.core.domain.models import LiveValue

    exam_folder = tmp_path / "exam"
    exam_folder.mkdir()
    _build_student_pdf(exam_folder / "Alice.pdf")
    window = korrektor_window
    deps = window.deps
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-live",
        exam_name="Mathe",
        folder_path=str(exam_folder),
        created_at=now,
        updated_at=now,
        standard_page_count=1,
        students=[StudentExam(student_id="alice", display_name="Alice", pdf_filename="Alice.pdf", pdf_page_count=1)],
        regions=[RegionAssignment("r-a", "", 1, RegionBox(0, 0, 100, 100), ["1A"], ["A"], is_read_complete=True)],
        tasks=[TaskDefinition(code="1A", name="1A", max_points=10.0)],
        pdf_annotations=[
            PdfAnnotation("anno-live", "Alice.pdf", 1, "text", "8", "#d62828", 10.0, 10.0, region_id="r-a", live_value=LiveValue("points", ("1A",), True)),
        ],
    )
    deps.exam_repository.save_exam(exam)
    stamped: list[str] = []
    warnings: list[str] = []
    monkeypatch.setattr(writeback_module, "add_mark_stamp", lambda page, annotation: stamped.append(annotation.content))
    monkeypatch.setattr(export_module.messagebox, "showwarning", lambda title, text: warnings.append(text))
    window._current_exam = exam
    try:
        deps.score_repository.save_score(exam=exam, student_id="alice", task_code="1A", points=6.0, max_points=10.0)
        window._save_correction_annotations_to_pdfs()
        assert stamped == ["6/10"] and warnings == []

        deps.score_repository.delete_score(exam=exam, student_id="alice", task_code="1A")
        window._save_correction_annotations_to_pdfs()
        # The mark keeps its last known value ("6/10", not "8" from placing): its fingerprint is
        # unchanged, so the PDF already carries it and is not rewritten - the hint still comes.
        assert stamped == ["6/10"]
        assert [item.content for item in window._current_exam.pdf_annotations] == ["6/10"]
        assert len(warnings) == 1 and "Alice, S. 1" in warnings[0] and "es fehlt die Bewertung von Aufgabe 1A" in warnings[0]
    finally:
        window._current_exam = None
        window.invalidate_doc_cache(["Alice.pdf"])
