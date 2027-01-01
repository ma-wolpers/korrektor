"""Real-Tk test: pages from a Nachscan are marked as new in the Zuschnitt and the Korrektur (synthetic data)."""

from __future__ import annotations

import pytest
from bw_gui.testing.theme_audit import audit_theme, format_findings
from bw_gui.theming import THEME_ORDER
from bw_gui.theming._theme_manager import get_theme
from correction_mouse import Mouse
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui.page_origin_texts import NEW_TEXT, OLD_TEXT
from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso

_BOX = RegionBox(50.0, 50.0, 300.0, 300.0)


@pytest.fixture
def nachscan_exam(korrektor_window, tmp_path):
    """``open(added)``: Anna has pages 1-3 and an extra sheet 4, ``added`` of them from a Nachscan; Ben has 1-3, all old.

    Superseiten-Bereiche A (1A), B (2A, 2B) and C (3A) on pages 1-3, Anna's own Bereich D (3A) on page 4.
    """
    window = korrektor_window
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "a.pdf", 4, "A")
    build_pdf(folder / "b.pdf", 3, "B")

    def open_exam(added: tuple[int, ...], marks: tuple[PdfAnnotation, ...] = ()):
        now = utc_now_iso()
        shared = [RegionAssignment(f"r{page}", "", page, _BOX, codes, [name]) for page, codes, name in ((1, ["1A"], "A"), (2, ["2A", "2B"], "B"), (3, ["3A"], "C"))]
        exam = ExamProject(
            exam_id="exam-herkunft", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=3,
            students=[StudentExam("a", "Anna", "a.pdf", 4, added_pages=added), StudentExam("b", "Ben", "b.pdf", 3)],
            regions=[*shared, RegionAssignment("own", "a.pdf", 4, _BOX, ["3A"], ["D"])],
            tasks=[TaskDefinition(code, code, 2.0) for code in ("1A", "2A", "2B", "3A")], pdf_annotations=list(marks),
        )
        exam_file = window.deps.exam_repository.save_exam(exam)
        window._extra_all_pages_var.set(False)
        window._superpage_var.set(False)
        window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
        return window

    yield open_exam
    window._superpage_var.set(False)
    window._extra_all_pages_var.set(False)
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window.update()


def _texts(canvas) -> list[str]:
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]


def _labels(canvas) -> list[str]:
    """The labels "● neu"/"alt" on a canvas."""
    return [text for text in _texts(canvas) if text in (NEW_TEXT, OLD_TEXT)]


def _entries(dropdown) -> list[str]:
    return list(dropdown.widget.cget("values"))


def test_zuschnitt_marks_page_frames_and_selections_in_both_steps(nachscan_exam):
    window = nachscan_exam((3, 4))
    window._start_reading_mode()
    settle(window)
    canvas = window._reading_canvas
    assert _labels(canvas) == [OLD_TEXT] and "A · 1A:2" in _texts(canvas)
    assert _entries(window._reading_student_dropdown) == ["Anna ●", "Ben"]
    assert _entries(window._reading_page_dropdown) == ["Seite 1", "Seite 2", "Seite 3 ●", "Seite 4 ●"]
    window._change_zuschnitt_page(2)
    assert _labels(canvas) == [NEW_TEXT] and "C · 3A:2 ●" in _texts(canvas)
    window._refresh_page_regions()
    assert _labels(canvas) == [NEW_TEXT]  # drawn anew with the frames, never twice

    window._superpage_var.set(True)
    window._on_superpage_toggle()
    assert _labels(canvas) == [] and "C · 3A:2" in _texts(canvas) and window._reading_info_var.get().endswith(f"{NEW_TEXT} bei 1")
    window._superpage_var.set(False)
    window._on_superpage_toggle()
    window._change_zuschnitt_abgabe(1)
    assert _labels(canvas) == []  # Ben has no new page, so no "alt" either

    window._start_extra_mode()
    settle(window)
    assert _entries(window._extra_student_dropdown) == ["Anna ●"] and _entries(window._extra_page_dropdown) == ["Seite 4 ●"]
    assert _labels(canvas) == [NEW_TEXT] and "D · 3A:2 ●" in _texts(canvas)


def test_an_exam_without_a_nachscan_looks_as_before(nachscan_exam):
    window = nachscan_exam(())
    window._start_reading_mode()
    settle(window)
    assert _labels(window._reading_canvas) == [] and not any("●" in text for text in _texts(window._reading_canvas))
    assert _entries(window._reading_student_dropdown) == ["Anna", "Ben"]


def test_the_label_follows_every_theme(nachscan_exam):
    window = nachscan_exam((1,))
    window._start_reading_mode()
    settle(window)
    canvas, before = window._reading_canvas, window._tooltip_theme_key
    try:
        for theme_key in THEME_ORDER:
            window.apply_theme(theme_key)
            window.update_idletasks()
            theme = get_theme(theme_key)
            (box,), (text,) = canvas.find_withtag("page_origin_new"), canvas.find_withtag("page_origin_text")
            assert (canvas.itemcget(box, "fill"), canvas.itemcget(text, "fill")) == (theme["info_soft"], theme["fg_primary"]), theme_key
            findings = audit_theme(window._reading_view, theme.values())
            assert not findings, f"{theme_key}:\n{format_findings(findings)}"
    finally:
        window.apply_theme(before)


def _start_correction(window, code: str = "2A") -> None:
    window._start_correction_mode()
    settle(window, 150)
    window._go_to_correction_task(code)


def _task_entry(window, code: str) -> str:
    dropdown = window._correction_task_dropdown
    return _entries(dropdown)[dropdown.keys.index(code)]


def test_the_korrektur_marks_a_task_until_it_is_evaluated_and_undo_brings_it_back(nachscan_exam):
    """2A and 2B share Anna's new page 2: points for 2A say nothing about 2B."""
    window = nachscan_exam((2, 3, 4))
    _start_correction(window)
    canvas = window._correction_canvas
    assert _labels(canvas) == [NEW_TEXT] and "Seite 2" in _texts(canvas)
    assert [_task_entry(window, code) for code in ("1A", "2A", "2B")] == ["1A (2 P.)", "2A (2 P.) · ● 1", "2B (2 P.) · ● 1"]
    assert _entries(window._correction_student_dropdown) == [f"Anna (1/2, {NEW_TEXT})", "Ben (2/2)"]
    window._change_correction_student(1)
    assert _labels(canvas) == []  # Ben had page 2 from the start
    window._change_correction_student(1)

    window._correction_points_var.set("1")
    assert window._commit_points_if_possible()
    assert _labels(canvas) == [] and _task_entry(window, "2A") == "2A (2 P.)" and _task_entry(window, "2B") == "2B (2 P.) · ● 1"
    assert _entries(window._correction_student_dropdown)[0] == "Anna (1/2)"
    window._controller.undo()
    settle(window)
    assert _labels(canvas) == [NEW_TEXT] and _task_entry(window, "2A") == "2A (2 P.) · ● 1"

    window._go_to_correction_task("3A")
    assert _labels(canvas) == [NEW_TEXT, NEW_TEXT] and "Seite 4 · Einzelseite" in _texts(canvas)
    window._go_to_correction_task("1A")
    assert _labels(canvas) == []  # page 1 was there before


def test_the_pages_of_step_two_are_marked_like_in_the_zuschnitt(nachscan_exam):
    window = nachscan_exam((3, 4))
    _start_correction(window, "1A")
    window._toggle_correction_step()
    window._results_superpage_var.set(False)
    window._on_results_superpage_toggled()
    canvas = window._correction_canvas
    assert _labels(canvas) == [OLD_TEXT]
    assert _entries(window._results_page_dropdown) == ["Seite 1", "Seite 2", "Seite 3 ●", "Seite 4 ●"]
    assert _entries(window._correction_student_dropdown) == [f"Anna (1/2, {NEW_TEXT})", "Ben (2/2)"]
    window._change_results_page(2)
    assert _labels(canvas) == [NEW_TEXT]
    window._results_superpage_var.set(True)
    window._on_results_superpage_toggled()
    assert _labels(canvas) == [] and not any("●" in entry for entry in _entries(window._results_page_dropdown))
    assert window._correction_notice_var.get().endswith(f" · {NEW_TEXT} bei 1")


def test_without_a_nachscan_no_score_file_is_read_for_the_signs(nachscan_exam, monkeypatch):
    window = nachscan_exam(())
    _start_correction(window)
    with monkeypatch.context() as patch:
        patch.setattr(window._controller, "load_scores_for_exam", lambda **_k: pytest.fail("nothing is new, nothing to look up"))
        window._show_correction_origin()
        window._read_new_regions()
    assert _labels(window._correction_canvas) == [] and "●" not in _task_entry(window, "2A")


def test_a_mark_ends_it_for_its_task_only_and_at_once(nachscan_exam):
    window = nachscan_exam((2, 3, 4))
    _start_correction(window)
    window._set_correction_marker_tool("check")
    segment = window._correction_segments[0]
    Mouse(window).click((120.0, segment.y_offset + 120.0))
    assert [mark.task_code for mark in window._current_exam.pdf_annotations] == ["2A"]
    assert _labels(window._correction_canvas) == [] and _task_entry(window, "2A") == "2A (2 P.)"
    assert _task_entry(window, "2B") == "2B (2 P.) · ● 1"
    window._controller.undo()
    settle(window)
    assert _labels(window._correction_canvas) == [NEW_TEXT]
