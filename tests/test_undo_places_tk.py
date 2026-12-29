"""Undo in the correction names the place of the step and goes there (synthetic data, shared `korrektor_window`)."""

from __future__ import annotations

from test_correction_navigation_tk import _pick, _saved
from test_correction_results_tk import _click_pdf, results  # noqa: F401  (fixture)
from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from tk_test_support import settle

from korrektor.core.domain.mark_factory import new_mark
from korrektor.core.domain.mark_kinds import MarkKind


def _shown(window) -> tuple[str, str]:
    """``(person, task)`` on the screen."""
    return window._current_correction_student().student_id, window._correction_task_code


def _place_mark(window, *, region_id: str = "sup", page: int = 1, x: float = 100.0, y: float = 100.0) -> str:
    """Put a tick on the shown person's page; returns its id."""
    student = window._current_correction_student()
    mark = new_mark(
        MarkKind.SYMBOL, "✓", page_number=page, color_hex="#d62828", x=x, y=y, region_id=region_id, font_size=20.0,
        student_pdf=student.pdf_filename, task_code=window._correction_task_code,
    )
    window._current_exam = window._controller.place_annotations_immediate(exam=window._current_exam, annotations=[mark])
    window._render_correction_preview()
    return mark.annotation_id


def test_undo_goes_back_to_the_person_and_names_them(correction):  # noqa: F811
    window = correction
    mark_id = _place_mark(window)
    _pick(window._correction_student_dropdown, "ben")
    assert window._controller.undo_label() == "Markierung gesetzt (Anna, 1A)"

    assert window._controller.undo()
    assert _shown(window) == ("anna", "1A") and window._annotation_by_id(mark_id) is None
    assert window._correction_student_dropdown.selected_key == "anna"
    assert window._status_var.get() == "Rückgängig: Markierung gesetzt (Anna, 1A)"

    _pick(window._correction_student_dropdown, "ben")
    assert window._controller.redo()
    assert _shown(window) == ("anna", "1A") and window._annotation_by_id(mark_id) is not None
    assert window._status_var.get() == "Wiederholt: Markierung gesetzt (Anna, 1A)"


def test_points_come_back_at_the_other_person_and_task_and_stay_so(correction):  # noqa: F811
    """The jump saves the fields of what it leaves; the undone value must survive that."""
    window = correction
    window._correction_points_var.set("2")
    _pick(window._correction_task_dropdown, "1B")
    _pick(window._correction_student_dropdown, "ben")

    assert window._controller.undo()
    settle(window)
    assert _shown(window) == ("anna", "1A") and window._correction_points_var.get() == ""
    assert _saved(window, "anna", "1A")[0] is None and _saved(window, "ben", "1B")[0] is None
    assert window._controller.can_redo()  # nothing was saved by the way
    assert window._controller.redo() and _saved(window, "anna", "1A")[0] == "2.00"


def test_a_task_that_shares_the_bereich_stays_open(correction):  # noqa: F811
    window = correction
    _place_mark(window)
    _pick(window._correction_task_dropdown, "1B")
    _pick(window._correction_student_dropdown, "ben")
    assert window._controller.undo()
    assert _shown(window) == ("anna", "1B")


def test_the_view_scrolls_to_a_change_outside_of_it_only(correction):  # noqa: F811
    window = correction
    canvas = window._correction_canvas
    _place_mark(window, region_id="anna2", page=2, x=200.0, y=590.0)  # near the lower end of the second crop
    window._change_correction_zoom(100)
    settle(window)
    canvas.yview_moveto(0.0)
    assert window._controller.undo()
    assert canvas.canvasy(0) > 0

    before = canvas.canvasy(0)
    assert window._controller.redo() and canvas.canvasy(0) == before


def test_steps_without_a_place_and_other_exams_move_nothing(correction, tmp_path, monkeypatch):  # noqa: F811
    window = correction
    _place_mark(window)
    _pick(window._correction_student_dropdown, "ben")
    window._current_exam.exam_id = "other"  # the step belongs to an exam that is not open now
    assert window._controller.undo_label() == "Markierung gesetzt („Mathe“, Anna, 1A)"
    action = window._controller._deps.undo_history.peek_undo_action()
    window.show_step_place(action.place)
    assert _shown(window) == ("ben", "1A")
    window._current_exam.exam_id = action.place.exam_id


def test_undo_of_an_inserted_value_returns_to_schritt_2_and_its_page(results):  # noqa: F811
    window = results
    window._results_kind_var.set("Punkte")
    window._results_superpage_var.set(False)
    window._go_to_results_page(2)
    assert _click_pdf(window, 500, 700)
    window._go_to_results_page(1)
    window._switch_correction_step("tasks")
    _pick(window._correction_student_dropdown, "ben")

    assert window._controller.undo()
    assert window._correction_in_results_step() and window._results_page == 2
    assert window._current_correction_student().student_id == "anna"
    assert window._status_var.get() == "Rückgängig: Punkte eingefügt (Anna, Seite 2)"
