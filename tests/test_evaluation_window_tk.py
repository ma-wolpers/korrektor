"""Evaluation window with real Tk: overview, clicks, keys, feedback page incl. undo/redo (synthetic data)."""

from __future__ import annotations

import pytest
from tk_test_support import build_pdf, settle

from korrektor.adapters.gui import dialog_services
from korrektor.core.domain.course_grades import CourseGrades
from korrektor.core.domain.grading_scale import SCALE_TYPE_SCHOOL_1_6, GradeThreshold, GradingScaleSnapshot
from korrektor.core.domain.report_sections import ALL_REPORT_SECTIONS
from korrektor.core.domain.task_notes import TaskNote
from korrektor.core.domain.models import (
    ExamProject, PdfAnnotation, PersonTaskCompletion, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso,
)
from bw_gui.testing.keys import press_key

CONTROL = 0x4


def _exam(folder) -> ExamProject:
    now = utc_now_iso()
    return ExamProject(
        exam_id="exam-evaluation", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=1,
        students=[StudentExam(n.lower(), n, f"{n}.pdf", 1) for n in ("Anna", "Ben", "Cara")],
        regions=[RegionAssignment("sup", "", 1, RegionBox(20, 20, 500, 400), ["1A", "1B"], ["A"])],
        tasks=[TaskDefinition("1A", "1A", 2.0), TaskDefinition("1B", "1B", 8.0)],
        person_task_completions=[PersonTaskCompletion("anna", "1A")],
        grading_scale_snapshot=GradingScaleSnapshot(
            "s", "Schule", "Mathe", "8", "X", SCALE_TYPE_SCHOOL_1_6,
            thresholds=[GradeThreshold(80.0, "1"), GradeThreshold(50.0, "2"), GradeThreshold(0.0, "3")],
        ),
        pdf_annotations=[
            PdfAnnotation("m1", "Anna.pdf", 1, "symbol", "✓", "#d62828", 50, 50, task_code="1A", region_id="sup"),
            PdfAnnotation("m2", "Ben.pdf", 1, "symbol", "✓", "#d62828", 50, 50, task_code="1A", region_id="sup"),
            PdfAnnotation("m3", "Ben.pdf", 1, "symbol", "△", "#d62828", 60, 60, task_code="1B", region_id="sup"),
        ],
    )


@pytest.fixture
def evaluation(korrektor_window, tmp_path, monkeypatch):
    window = korrektor_window
    shown: list[str] = []
    for name in ("showinfo", "showwarning", "showerror"):
        monkeypatch.setattr(dialog_services.messagebox, name, lambda title, text, **_: shown.append(text))
    folder = tmp_path / "exam"
    folder.mkdir()
    for name in ("Anna", "Ben", "Cara"):
        build_pdf(folder / f"{name}.pdf", 1, name)
    exam = _exam(folder)
    exam_file = window.deps.exam_repository.save_exam(exam)
    scores = window.deps.score_repository
    for student_id, task, points in (("anna", "1A", 2.0), ("anna", "1B", 8.0), ("ben", "1A", 0.0)):
        scores.save_score(exam=exam, student_id=student_id, task_code=task, points=points, max_points=2.0 if task == "1A" else 8.0)
    window.open_exam_detail(window.deps.exam_repository.load_exam(exam_file), exam_file)
    window._open_evaluation_popup()
    settle(window, 150)
    window.shown = shown
    yield window
    window._close_evaluation_popup()
    window._return_to_overview()
    window.update()


def _cell_center(tree, item: str, column: str) -> tuple[int, int]:
    x, y, width, height = tree.bbox(item, column)
    return x + width // 2, y + height // 2


def _click(tree, x: int, y: int, state: int = 0) -> None:
    tree.event_generate("<ButtonPress-1>", x=x, y=y, state=state)
    tree.event_generate("<ButtonRelease-1>", x=x, y=y, state=state)
    tree.update()


def test_overview_shows_scored_zero_unscored_grade_and_footers(evaluation):
    tree = evaluation._evaluation_overview_tree
    assert tree.item("anna", "values")[1:5] == ("2", "8", "10 / 10", "1")
    assert tree.item("ben", "values")[1:3] == ("0", "–")  # 0 points scored, 1B unscored
    assert tree.item("ben", "values")[4] == "–"  # no grade (incomplete)
    assert tree.item("footer:scored", "values")[1:3] == ("2/3", "1/3")
    assert tree.item("footer:finished", "values")[1] == "1/3"
    assert "Ohne Note: 2 (unvollständig bewertet)" in evaluation._evaluation_grades_note_var.get()


def test_real_click_on_task_header_and_on_name(evaluation):
    tree = evaluation._evaluation_overview_tree
    x, _y = _cell_center(tree, "anna", "t1")
    _click(tree, x, 5)  # header row of task column "1B"
    assert evaluation._evaluation_view == "task" and "1B" in evaluation._evaluation_task_name_var.get()
    evaluation._show_evaluation_view("overview")
    tree.update()
    before = tree.selection()
    _click(tree, *_cell_center(tree, "ben", "name"))
    assert evaluation._evaluation_view == "person" and evaluation._evaluation_person_name_var.get().startswith("Ben")
    assert tree.selection() == before


def test_ctrl_click_and_select_buttons_keep_multi_selection(evaluation):
    tree = evaluation._evaluation_overview_tree
    _click(tree, *_cell_center(tree, "anna", "t0"))
    _click(tree, *_cell_center(tree, "cara", "t0"), state=CONTROL)
    _click(tree, *_cell_center(tree, "ben", "name"), state=CONTROL)  # Ctrl on a name selects, does not navigate
    assert evaluation._evaluation_view == "overview"
    assert evaluation._evaluation_selected_ids() == ["anna", "ben", "cara"]
    _click(tree, *_cell_center(tree, "footer:avg", "t0"), state=CONTROL)
    assert evaluation._evaluation_selected_ids() == ["anna", "ben", "cara"] and "footer:avg" not in tree.selection()
    evaluation._select_all_evaluation_rows()
    assert len(tree.selection()) == 3


def test_keys_in_the_right_view_and_back_keeps_selection(evaluation):
    tree = evaluation._evaluation_overview_tree
    evaluation._select_all_evaluation_rows()
    assert not press_key(tree, "Left")  # overview: let through
    evaluation._show_evaluation_person("anna")
    assert press_key(tree, "Right")
    assert evaluation._evaluation_person_name_var.get().startswith("Ben")
    assert press_key(tree, "BackSpace")
    assert evaluation._evaluation_view == "overview" and len(tree.selection()) == 3
    evaluation._show_evaluation_task("1A")
    assert press_key(tree, "Right") and "1B" in evaluation._evaluation_task_name_var.get()


def test_feedback_page_mixed_selection_and_undo_redo_refresh_the_status(evaluation):
    window = evaluation
    tree = window._evaluation_overview_tree
    window._evaluation_overview_tree.selection_set(["anna"])
    window._append_evaluation_feedback()
    assert tree.item("anna", "values")[-1] == "✓"
    window._evaluation_overview_tree.selection_set(["anna", "ben"])
    window._remove_evaluation_feedback()  # ben has no page -> skipped, named
    assert tree.item("anna", "values")[-1] == ""
    assert "1 ohne Feedbackseite übersprungen" in window._status_var.get()
    assert window._controller.undo()  # page comes back
    assert window._evaluation_overview_tree.item("anna", "values")[-1] == "✓"
    assert window._controller.redo()
    assert window._evaluation_overview_tree.item("anna", "values")[-1] == ""


def test_feedback_page_error_keeps_the_status(evaluation, monkeypatch):
    def _boom(*_args, **_kwargs):
        raise OSError("Datei gesperrt")

    monkeypatch.setattr("korrektor.adapters.gui.ui_intent_controller_student_result_pdf_export.append_marked_stats_page", _boom)
    evaluation._evaluation_overview_tree.selection_set(["anna", "ben"])
    evaluation._append_evaluation_feedback()
    assert evaluation._evaluation_overview_tree.item("anna", "values")[-1] == ""
    assert any("Datei gesperrt" in text for text in evaluation.shown)


def test_earlier_notes_are_shown_for_the_person_they_belong_to(evaluation):
    evaluation._current_exam.task_comments = {"ben": {"1B": "Nachfragen", "1A": "Rechenweg fehlt", "9": "Aufgabe gibt es nicht mehr"}}
    evaluation._show_evaluation_person("ben")
    text = evaluation._evaluation_person_notes_var.get()
    assert evaluation._evaluation_person_notes.winfo_manager() == "pack"
    assert text.splitlines()[1:] == ["1A: Rechenweg fehlt", "1B: Nachfragen"]
    evaluation._show_evaluation_person("anna")
    assert evaluation._evaluation_person_notes.winfo_manager() == ""


def test_task_view_and_symbols_view(evaluation):
    evaluation._show_evaluation_task("1A")
    task_tree = evaluation._evaluation_task_tree
    assert [task_tree.item(item, "values")[1] for item in task_tree.get_children()] == ["2 / 2", "0 / 2", "– / 2"]
    assert [task_tree.item(item, "values")[3] for item in task_tree.get_children()] == ["✓", "", ""]
    evaluation._show_evaluation_view("symbols")
    labels = [usage.label for usage in evaluation._evaluation_symbol_usages]
    assert labels == ["Richtig", "△"]
    assert evaluation._evaluation_symbol_usages[0].submission_count == 2


def test_symbol_legend_export_from_the_symbols_view(evaluation, monkeypatch, tmp_path):
    target = tmp_path / "legende.pdf"
    monkeypatch.setattr(dialog_services.filedialog, "asksaveasfilename", lambda **_: str(target))
    evaluation._show_evaluation_view("symbols")
    assert str(evaluation._evaluation_legend_button.cget("state")) == "normal"
    evaluation._export_evaluation_legend()
    assert target.is_file()


def test_symbols_view_without_symbols_disables_the_export(evaluation):
    evaluation._current_exam.pdf_annotations = []
    evaluation._show_evaluation_view("symbols")
    assert str(evaluation._evaluation_legend_button.cget("state")) == "disabled"
    assert evaluation._controller.export_symbol_legend_for_exam(exam=evaluation._current_exam, color_hex="#000000") is None
    assert any("noch keine Symbole" in text for text in evaluation.shown)


def test_bonus_task_in_header_sum_grade_person_and_task_view(evaluation):
    """1B (8 P.) as bonus: the maximum is 2, Anna has 10 / 2 (500 %) and the best grade."""
    evaluation._current_exam.tasks[1].is_bonus = True
    evaluation._refresh_evaluation()
    tree = evaluation._evaluation_overview_tree
    assert tree.heading("t0", "text") == "1A (2)" and tree.heading("t1", "text") == "1B (+8)"
    assert tree.item("anna", "values")[3:5] == ("10 / 2", "1")
    assert tree.item("ben", "values")[3] == "– / 2"  # unscored bonus: total stays open

    evaluation._show_evaluation_person("anna")
    tasks_tree = evaluation._evaluation_person_tasks_tree
    assert [tasks_tree.item(item, "values")[1] for item in tasks_tree.get_children()] == ["2 / 2", "8 / 8 (Bonus)"]
    evaluation._show_evaluation_task("1B")
    assert evaluation._evaluation_task_stats_var.get().startswith("Bonusaufgabe · Max. 8 Punkte")


def _descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from _descendants(child)


def _button(popup, text: str):
    return next(w for w in _descendants(popup) if "text" in w.keys() and w.cget("text") == text)


def _open_grade_assignment(window, tmp_path, monkeypatch, csv_text: str):
    """Import from the evaluation with a fixed file; returns the assignment popup."""
    csv_file = tmp_path / "trend.csv"
    csv_file.write_bytes(csv_text.encode("utf-8-sig"))
    monkeypatch.setattr(dialog_services.filedialog, "askopenfilename", lambda **_k: str(csv_file))
    window._import_course_grades(from_evaluation=True)
    settle(window, 50)
    assert not window._evaluation_open()  # no nested modal windows
    return window._course_grade_popup


def test_course_grades_are_read_assigned_shown_and_undone(evaluation, tmp_path, monkeypatch):
    window = evaluation
    popup = _open_grade_assignment(window, tmp_path, monkeypatch, "Name;Gesamtnote\r\nAnna;2-\r\nBen;3\r\nCara;\r\nDora;1\r\n")
    texts = [w.cget("text") for w in _descendants(popup) if "text" in w.keys()]
    assert any("Spalte „Gesamtnote“ · 4 Namen" in str(t) for t in texts)
    _button(popup, "Übernehmen").invoke()
    settle(window, 50)
    assert window._current_exam.course_grades.label == "Gesamtnote"
    assert window._current_exam.course_grades.grade_by_student == {"anna": "2-", "ben": "3"}
    tree = window._evaluation_overview_tree  # evaluation reopened
    assert "course" in tree["displaycolumns"] and tree.heading("course", "text") == "Gesamtnote"
    assert tree.item("anna", "values")[-2] == "2-"
    assert window._controller.undo()
    settle(window, 50)
    assert window._current_exam.course_grades is None
    assert "course" not in window._evaluation_overview_tree["displaycolumns"]


def test_one_csv_name_for_two_people_is_refused(evaluation, tmp_path, monkeypatch):
    window = evaluation
    popup = _open_grade_assignment(window, tmp_path, monkeypatch, "Name;Note\nAnna;1\nBen;2\n")
    combos = [w for w in _descendants(popup) if w.winfo_class() == "TCombobox"]
    combos[1].set("Anna")  # Ben -> Anna as well
    _button(popup, "Übernehmen").invoke()
    assert any("„Anna“: Anna, Ben" in text for text in window.shown)
    assert window._current_exam.course_grades is None and popup.winfo_exists()
    popup._request_close()


def test_removing_course_grades_is_one_undo_step(evaluation):
    window = evaluation
    window._current_exam = window._controller.set_course_grades_immediate(
        exam=window._current_exam, course_grades=CourseGrades("Trendnote", {"anna": "2"})
    )
    window._remove_course_grades()
    assert window._current_exam.course_grades is None
    assert window._controller.undo()
    settle(window, 50)
    assert window._current_exam.course_grades == CourseGrades("Trendnote", {"anna": "2"})


def test_batch_export_names_the_course_grade_section(evaluation):
    window = evaluation
    window._close_evaluation_popup()
    window._open_batch_export_popup()
    texts = [w.cget("text") for w in _descendants(window._batch_export_popup) if "text" in w.keys()]
    assert "Eingelesene Note (keine eingelesen)" in texts
    window._close_batch_export_popup()
    window._current_exam = window._controller.set_course_grades_immediate(
        exam=window._current_exam, course_grades=CourseGrades("Endnote", {"anna": "1"})
    )
    window._open_batch_export_popup()
    texts = [w.cget("text") for w in _descendants(window._batch_export_popup) if "text" in w.keys()]
    assert "Eingelesene Note (Endnote)" in texts and window._batch_export_section_vars["course_grade"].get()
    window._close_batch_export_popup()


def test_the_note_on_the_task_is_edited_here_and_arrows_belong_to_its_text(evaluation):
    window, note = evaluation, evaluation._evaluation_note
    window._show_evaluation_task("1A")
    note.field.text.focus_force()
    settle(window, 50)
    note.field.set("Rechenweg üben")
    assert not press_key(note.field.text, "Right") and window._evaluation_task_cursor == 0
    window._on_evaluation_arrow(1)
    assert window._current_exam.task_notes == {"1A": TaskNote("Rechenweg üben")} and note.field.get() == ""
    window._on_evaluation_arrow(-1)
    assert note.field.get() == "Rechenweg üben"
    assert window._controller.undo()
    assert note.field.get() == "" and window._current_exam.task_notes == {}
    note.field.set("Einheiten")
    assert press_key(note.field.text, "Escape")
    assert window._evaluation_open() and window._current_exam.task_notes["1A"].text == "Einheiten"


def test_closing_or_leaving_the_view_saves_the_note_and_stays_if_that_fails(evaluation, monkeypatch):
    window, note = evaluation, evaluation._evaluation_note
    window._show_evaluation_task("1A")
    note.field.set("Einheiten")
    with monkeypatch.context() as broken:
        broken.setattr(window._controller, "_save_exam_guarded", lambda _exam: None)
        window._show_evaluation_view("overview")
        window._on_evaluation_arrow(1)
        window._close_evaluation_popup()
        assert window._evaluation_open() and window._evaluation_view == "task" and window._evaluation_task_cursor == 0
    assert note.field.get() == "Einheiten"
    window._close_evaluation_popup()
    assert not window._evaluation_open() and window._current_exam.task_notes["1A"].text == "Einheiten"


def test_a_name_in_the_text_for_the_class_is_said_once(evaluation):
    window, note = evaluation, evaluation._evaluation_note
    window._show_evaluation_task("1A")
    note.field.set("Annas Rechenweg ansehen")
    note.save()
    assert window.shown == []
    note.for_class_box.invoke()
    assert len(window.shown) == 1 and "Annas" in window.shown[0]
    note.field.set("Annas Rechenweg noch einmal ansehen")
    note.save()
    assert len(window.shown) == 1 and window._current_exam.task_notes["1A"].for_class


def test_appended_pages_are_named_as_outdated_and_a_too_long_note_stops_every_export(evaluation, tmp_path):
    window, note = evaluation, evaluation._evaluation_note
    window._select_all_evaluation_rows()
    window._append_evaluation_feedback()
    window._show_evaluation_task("1A")
    note.field.set("Nur für mich")
    note.save()
    assert "Feedbackseite" not in window._status_var.get()
    note.for_class_box.invoke()
    assert "anhängen/aktualisieren" in window._status_var.get()
    note.field.set("\n".join(["Zeile"] * 60))
    note.save()
    pages = {path.name: path.read_bytes() for path in (tmp_path / "exam").glob("*.pdf")}
    window._append_evaluation_feedback()
    common = {"exam": window._current_exam, "student_ids": ["anna"], "scores": window._evaluation_scores,
              "chart_type": "Balken", "chart_scope": "Pro Aufgabe", "output_dir": tmp_path}
    assert window._controller.export_student_results(**common, file_extension="png") is None
    batch = {**common, "per_student_folders": False, "filename_template": "{Name}"}
    assert window._controller.export_students_batch(**batch, sections=ALL_REPORT_SECTIONS) is None
    assert len(window.shown) == 3 and all("Zeilen Platz" in text and "1A" in text for text in window.shown)
    assert pages == {path.name: path.read_bytes() for path in (tmp_path / "exam").glob("*.pdf")}
    assert not list(tmp_path.glob("*.png")) and not list(tmp_path.glob("*.pdf"))
    assert window._controller.export_students_batch(**batch, sections=ALL_REPORT_SECTIONS - {"class_notes"}) == (["Anna"], [])
