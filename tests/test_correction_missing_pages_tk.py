"""Correction with missing pages: persons without the task are skipped, everything else counts only those who have it.

Synthetic exam of three pages: 1A on page 1, 2A on page 2, 3A on pages 2 and 3.
Anna is complete, Ben lacks page 2, Cleo lacks pages 1 and 2.
"""

from __future__ import annotations

import pytest
from test_correction_segments_tk import _canvas_text
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.models import ExamProject, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso


def _region(region_id: str, page: int, codes: list[str]) -> RegionAssignment:
    return RegionAssignment(region_id, "", page, RegionBox(20, 20, 560, 300), codes, [region_id.upper()])


@pytest.fixture
def correction(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    messages: list[str] = []
    for name in ("showinfo", "showerror", "showwarning"):
        monkeypatch.setattr(dialog_services.messagebox, name, lambda title, text, **_k: messages.append(text))
    folder = tmp_path / "exam"
    folder.mkdir()
    students = [
        StudentExam("anna", "Anna", "anna.pdf", 3),
        StudentExam("ben", "Ben", "ben.pdf", 2, missing_pages=(2,)),
        StudentExam("cleo", "Cleo", "cleo.pdf", 1, missing_pages=(1, 2)),
    ]
    for student in students:
        build_pdf(folder / student.pdf_filename, student.pdf_page_count, student.display_name)
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-missing", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=3,
        students=students,
        regions=[_region("a", 1, ["1A"]), _region("b", 2, ["2A", "3A"]), _region("c", 3, ["3A"])],
        tasks=[TaskDefinition(code, code, 2.0) for code in ("1A", "2A", "3A")],
        name_region=RegionBox(20, 20, 300, 100), name_region_page=1,
    )
    exam_file = window.deps.exam_repository.save_exam(exam)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._correction_start_task_var.set("1A")
    window._start_correction_mode()
    settle(window)
    yield window, messages
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window.update()


def _person(window) -> str:
    return window._current_correction_student().display_name


def test_arrows_pass_over_persons_without_the_task_and_name_them(correction):
    window, _messages = correction
    assert "Cleo (Seite fehlt)" in window._status_var.get()  # known right from the start
    window._change_correction_student(1)
    assert _person(window) == "Ben"
    window._change_correction_student(1)
    assert _person(window) == "Anna" and window._status_var.get() == "Übersprungen: Cleo (Seite fehlt)"
    window._change_correction_student(-1)
    assert _person(window) == "Ben"


def test_a_task_change_leaves_a_person_without_the_new_task(correction):
    window, _messages = correction
    window._change_correction_student(1)
    window._correction_points_var.set("2")
    window._go_to_correction_task("2A")
    assert _person(window) == "Anna" and window._correction_points_var.get() == ""
    assert window._controller.load_saved_points(exam=window._current_exam, student_id="ben", task_code="1A") == "2.00"
    assert "Ben (Seite fehlt), Cleo (Seite fehlt)" in window._status_var.get()
    window._change_correction_student(1)
    assert _person(window) == "Anna"  # nobody else has 2A


def test_a_half_missing_task_is_corrected_normally_with_a_hint(correction):
    window, _messages = correction
    window._go_to_correction_task("3A")
    window._change_correction_student(1)
    assert _person(window) == "Ben" and len(window._correction_segments) == 1
    assert window._correction_notice_var.get() == "Seite 2 fehlt im Scan" and window._correction_notice.winfo_manager()


def test_a_skipped_person_stays_selectable_and_recorded_points_bring_them_back(correction):
    window, _messages = correction
    dropdown = window._correction_student_dropdown
    assert "Cleo (3/3, Seite fehlt)" in dropdown.widget.cget("values")
    window._on_correction_student_picked("cleo")
    assert _person(window) == "Cleo" and "Seite 1 fehlt im Scan" in _canvas_text(window)
    window._correction_points_var.set("1")  # from the paper
    window._change_correction_student(1)
    assert _person(window) == "Anna"
    window._change_correction_student(-1)
    assert _person(window) == "Cleo" and "Cleo (3/3, Seite fehlt)" not in dropdown.widget.cget("values")


def test_finished_for_all_needs_only_the_persons_who_have_the_task(correction):
    window, messages = correction
    for points in ("1", "2"):
        window._correction_points_var.set(points)
        window._change_correction_student(1)
    assert window._correction_finished_all_hint_var.get() == "0/2 fertig"
    window._on_correction_finished_all_toggled(True)
    assert window._correction_finished_all_hint_var.get() == "2/2 fertig" and messages == []
    assert {item.student_id for item in window._current_exam.person_task_completions} == {"anna", "ben"}
    assert window._detail_regions.get() == "Fertig korrigiert 1/3 Aufgaben"


def test_supersymbol_reaches_only_persons_with_the_page(correction):
    window, _messages = correction
    updated = window._controller.apply_super_symbol_immediate(
        exam=window._current_exam, region_id="a", page_number=1, matched_student_ids=["anna", "ben", "cleo"],
        content="✓", color_hex="#ff0000", font_size=14.0, x=50.0, y=50.0,
    )
    assert sorted(mark.student_pdf for mark in updated.pdf_annotations) == ["anna.pdf", "ben.pdf"]


def test_naming_shows_the_first_page_if_the_name_page_is_missing(correction):
    window, _messages = correction
    window._stop_correction_mode(silent=True)
    window.open_naming_window()
    view = window._naming_window_view
    settle(window, 150)
    window._toggle_naming_stage()
    window._change_naming_student(-1)
    settle(window)
    assert "Cleo" in view.info_var.get() and "Seite 1 fehlt im Scan, gezeigt wird Seite 3" in view.info_var.get()
    window._end_naming_window()
