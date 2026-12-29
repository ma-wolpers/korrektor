"""Korrektur-Schritt 2 "Ergebnisse eintragen": page view, inserting values, navigation (synthetic data, shared window)."""

from __future__ import annotations

import pytest
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.adapters.gui import ui_intent_controller as uic_module
from korrektor.core.domain.models import ExamProject, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso


def _exam(folder) -> ExamProject:
    """Anna has 2 pages, Ben 1; one Superseiten-Bereich on page 1 (40,40)-(400,300) with 1A and 1B, 2A on Anna's page 2."""
    now = utc_now_iso()
    return ExamProject(
        exam_id="exam-results", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=1,
        students=[StudentExam("anna", "Anna", "Anna.pdf", 2), StudentExam("ben", "Ben", "Ben.pdf", 1)],
        regions=[
            RegionAssignment("sup", "", 1, RegionBox(40, 40, 400, 300), ["1A", "1B"], ["A"]),
            RegionAssignment("anna2", "Anna.pdf", 2, RegionBox(40, 40, 400, 200), ["2A"], ["B"]),
        ],
        tasks=[TaskDefinition("1A", "1A", 2.0), TaskDefinition("1B", "1B", 2.0), TaskDefinition("2A", "2A", 4.0)],
    )


@pytest.fixture
def results(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    errors: list[str] = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(uic_module.messagebox, "showerror", lambda title, text, **_: errors.append(text))
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "Anna.pdf", 2, "Anna")
    build_pdf(folder / "Ben.pdf", 1, "Ben")
    exam_file = window.deps.exam_repository.save_exam(_exam(folder))
    exam = window.deps.exam_repository.load_exam(exam_file)
    for student_id, points in (("anna", (2.0, 1.0, 3.0)), ("ben", (1.0, 1.0, None))):
        for code, value in zip(("1A", "1B", "2A"), points):
            if value is not None:
                window.deps.score_repository.save_score(exam=exam, student_id=student_id, task_code=code, points=value, max_points=4.0)
    window.open_exam_detail(exam, exam_file)
    window._start_correction_mode()
    window._results_superpage_var.set(True)
    window._switch_correction_step("results")
    settle(window, 150)
    window.errors = errors
    yield window
    window._stop_correction_mode(silent=True)
    window._return_to_overview()
    window.update()


def _click_pdf(window, x: float, y: float) -> bool:
    """Click the shown page at PDF point ``(x, y)`` (outside every region in these tests)."""
    canvas_x, canvas_y = window._pdf_to_canvas_coords(x, y, window._correction_segments[0])
    return window._apply_results_value_at(canvas_x, canvas_y)


def _choose(window, kind: str, scope: str = "Gesamte Klausur") -> None:
    window._results_kind_var.set(kind)
    window._results_scope_var.set(scope)
    window._refresh_results_kind_state()


def test_inserted_values_lie_on_a_light_background_if_that_is_chosen(results):
    _choose(results, "Punkte")
    for chosen in (True, False):
        results._on_text_paper_ticked(chosen)
        assert _click_pdf(results, 300, 60 if chosen else 90)
        assert {mark.text_paper for mark in results._current_exam.pdf_annotations[-2:]} == {chosen}


def test_schritt_2_shows_the_whole_page_and_offers_every_task(results):
    window = results
    assert window._correction_title_var.get() == "Korrektur · Schritt 2: Ergebnisse eintragen"
    [segment] = window._correction_segments
    assert segment.holds_page_marks and segment.page_number == 1 and segment.clip_box == (0.0, 0.0, 595.0, 842.0)
    assert "Seite 1 | Superseite: 2 Personen" in window._correction_info_var.get()
    assert tuple(window._results_scope_combo["values"]) == ("Gesamte Klausur", "1A", "1B", "2A", "Aufgabe 1 gesamt (1A-B)")
    assert not window._correction_form_frame.winfo_ismapped() and window._results_controls_frame.winfo_ismapped()

    window._switch_correction_step("tasks")
    settle(window)
    assert [s.region_id for s in window._correction_segments] == ["sup"]
    assert window._correction_form_frame.winfo_ismapped() and not window._results_controls_frame.winfo_ismapped()


def test_a_click_on_the_superseite_inserts_for_everyone_outside_any_region_and_only_step_2_shows_it(results):
    window = results
    _choose(window, "Punkte", "Aufgabe 1 gesamt (1A-B)")

    assert _click_pdf(window, 500.0, 700.0)

    marks = window._current_exam.pdf_annotations
    assert sorted((m.student_pdf, m.content, m.page_number) for m in marks) == [("Anna.pdf", "3", 1), ("Ben.pdf", "2", 1)]
    assert all(m.page_level and m.region_id == "" and (m.x, m.y) == pytest.approx((500.0, 700.0), abs=0.5) for m in marks)
    assert len({m.sync_group_id for m in marks}) == 1
    anna_mark = next(m for m in marks if m.student_pdf == "Anna.pdf")
    assert anna_mark.annotation_id in window._mark_layer.items

    window._switch_correction_step("tasks")
    settle(window)
    assert window._current_correction_annotations() == []  # region view never shows Seitenmarken


def test_page_2_on_the_superseite_targets_only_who_has_it_and_the_einzelseite_only_the_person_shown(results):
    window = results
    _choose(window, "Prozent", "2A")
    window._change_results_page(1)
    settle(window)
    assert window._results_page == 2 and [s.student_id for s in window._results_target_students()] == ["anna"]
    assert dict(window._results_page_items())[2] == "Seite 2 (1 von 2)"
    assert _click_pdf(window, 300.0, 600.0)
    assert [(m.student_pdf, m.content) for m in window._current_exam.pdf_annotations] == [("Anna.pdf", "75 %")]

    window._results_superpage_var.set(False)
    window._on_results_superpage_toggled()
    window._change_correction_student(1)  # Ben has one page only: the view falls back to page 1
    settle(window)
    assert window._results_page == 1 and "Ben (2/2)" in window._correction_info_var.get()
    _choose(window, "Punkte", "1B")
    assert _click_pdf(window, 500.0, 100.0)
    assert [(m.student_pdf, m.content) for m in window._current_exam.pdf_annotations][-1:] == [("Ben.pdf", "1")]


def test_a_missing_value_or_scale_inserts_nothing_and_names_the_reason(results):
    window = results
    _choose(window, "Note")
    assert not _click_pdf(window, 500.0, 700.0)
    assert "Notenschlüssel" in window.errors[-1]

    window.deps.score_repository.delete_score(exam=window._current_exam, student_id="ben", task_code="1B")
    _choose(window, "Prozent")
    assert not _click_pdf(window, 500.0, 700.0)
    assert "Ben" in window.errors[-1] and "1B" in window.errors[-1]
    assert window._current_exam.pdf_annotations == []


def test_a_task_the_person_does_not_have_is_left_out_of_their_value(results):
    """2A lies only on Anna's page 2: Ben's percentage comes from 1A and 1B alone, and his 2A value is a dash."""
    window = results
    _choose(window, "Prozent")
    assert _click_pdf(window, 500.0, 700.0)
    _choose(window, "Punkte", "2A")
    assert _click_pdf(window, 500.0, 750.0)
    texts = {(mark.student_pdf, round(mark.y)): mark.content for mark in window._current_exam.pdf_annotations}
    assert texts == {("Anna.pdf", 700): "75 %", ("Ben.pdf", 700): "50 %", ("Anna.pdf", 750): "3", ("Ben.pdf", 750): "–"}


def test_dragging_an_inserted_value_moves_it_for_everyone(results):
    window = results
    _choose(window, "Punkte", "1A")
    _click_pdf(window, 500.0, 700.0)
    anna = next(m for m in window._current_exam.pdf_annotations if m.student_pdf == "Anna.pdf")
    start = window._pdf_to_canvas_coords(anna.x, anna.y, window._correction_segments[0])
    target = window._pdf_to_canvas_coords(450.0, 400.0, window._correction_segments[0])

    window._grab_mark(anna.annotation_id, start, alone=False, copies=False)
    pointer = type("Pointer", (), {"x": target[0] - window._correction_canvas.canvasx(0), "y": target[1] - window._correction_canvas.canvasy(0)})()
    window._on_correction_canvas_drag(pointer)
    window._on_correction_canvas_release(pointer)

    positions = {(round(m.x), round(m.y), m.page_level, m.region_id) for m in window._current_exam.pdf_annotations}
    assert positions == {(450, 400, True, "")}


def test_arrows_turn_pages_and_correction_keys_rest_in_schritt_2(results):
    window = results
    window._on_down_key(None)
    assert window._results_page == 2
    window._on_down_key(None)
    assert window._results_page == 2  # last page of the longest PDF
    window._on_up_key(None)
    assert window._results_page == 1
    assert window._on_digit_key("5") is None and window._correction_points_var.get() != "5"
