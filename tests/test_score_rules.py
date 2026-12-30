"""Score entries: points within 0..max of the task, checked before anything is written."""

from __future__ import annotations

from pathlib import Path

import pytest

from app_fake import AppWithoutOpenExam

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui import ui_intent_controller as uic_module
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.models import ExamProject, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso
from korrektor.core.domain.score_rules import points_error


class _FakeApp(AppWithoutOpenExam):
    def set_status(self, text: str) -> None:
        self.status = text

    def refresh_exam_content_in_place(self) -> None:
        pass

    def render_overview_rows(self, rows) -> None:
        pass

    def sync_current_exam_from_repository(self) -> None:
        pass


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    shown: list[str] = []
    monkeypatch.setattr(uic_module.messagebox, "showerror", lambda title, text, **_: shown.append(text))
    monkeypatch.setattr(uic_module.messagebox, "showinfo", lambda title, text, **_: shown.append(text))
    return shown


def _setup(tmp_path: Path) -> tuple[UiIntentController, ExamProject]:
    folder = tmp_path / "exam"
    folder.mkdir()
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="exam-scores", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=1,
        students=[StudentExam("anna", "Anna", "Anna.pdf", 1)],
        regions=[RegionAssignment("r", "", 1, RegionBox(0, 0, 100, 100), ["2A"], ["A"])],
        tasks=[TaskDefinition("2A", "2A", 4.0)],
    )
    controller = UiIntentController(app=_FakeApp(), deps=build_gui_dependencies(tmp_path / "app_data"))
    controller._deps.exam_repository.save_exam(exam)
    return controller, exam


@pytest.mark.parametrize(("points", "max_points", "message"), [
    (4.0, 4.0, None),
    (0.0, 4.0, None),
    (4.5, 4.0, "4.5 Punkte sind mehr als die 4 möglichen Punkte von Aufgabe 2A."),
    (-1.0, 4.0, "Punkte dürfen nicht negativ sein."),
])
def test_points_error(points, max_points, message):
    assert points_error(points, max_points, "2A") == message


def _save(controller, exam, points_text: str, max_text: str = "4", code: str = "2A") -> bool:
    return controller.save_score_immediate(exam=exam, student_id="anna", task_code=code, points_text=points_text, max_points_text=max_text)


def test_exactly_the_maximum_is_saved_more_is_rejected_without_any_change(tmp_path, errors):
    controller, exam = _setup(tmp_path)
    assert _save(controller, exam, "4")
    csv_before = (Path(exam.folder_path) / "korrektor_scores.csv").read_text(encoding="utf-8")
    history_before = controller._deps.undo_history.peek_undo()
    assert not _save(controller, exam, "5", max_text="9")  # the task's maximum (4) wins over the passed one
    assert errors[-1] == "5 Punkte sind mehr als die 4 möglichen Punkte von Aufgabe 2A."
    assert (Path(exam.folder_path) / "korrektor_scores.csv").read_text(encoding="utf-8") == csv_before
    assert controller._deps.undo_history.peek_undo() == history_before
    assert not _save(controller, exam, "-1")
    assert controller.load_saved_points(exam=exam, student_id="anna", task_code="2A") == "4.00"


def test_unknown_code_falls_back_to_the_passed_maximum(tmp_path, errors):
    controller, exam = _setup(tmp_path)
    assert _save(controller, exam, "3", max_text="3", code="X1")
    assert not _save(controller, exam, "3,5", max_text="3", code="X1")
    assert "von Aufgabe X1" in errors[-1]


def test_empty_field_without_a_stored_value_writes_nothing(tmp_path, errors):
    controller, exam = _setup(tmp_path)
    assert _save(controller, exam, "  ")
    assert not (Path(exam.folder_path) / "korrektor_scores.csv").exists()
    assert controller._deps.undo_history.peek_undo() is None and not errors


def test_typed_points_off_the_point_step_are_rejected_full_points_always_fit(tmp_path, errors):
    """User decision 2026-12-30: no less than the smallest step (default 0,5); the full points of a task always go."""
    controller, exam = _setup(tmp_path)
    assert not _save(controller, exam, "0,75")
    assert errors[-1].startswith("0,75 P geht nicht: Punkte gehen in Schritten von 0,5 P (Aufgabe 2A).")
    assert controller.load_saved_points(exam=exam, student_id="anna", task_code="2A") is None
    assert _save(controller, exam, "1,5")
    exam.tasks.append(TaskDefinition("2B", "2B", 2.25))
    assert _save(controller, exam, "2,25", code="2B")  # the full points, though off the step
    assert not _save(controller, exam, "1,25", code="2B")


def test_a_stored_value_off_the_step_passes_unchanged_so_switching_never_nags(tmp_path, errors):
    """The commit on every task/person switch writes the unchanged field (points from before the setting)."""
    controller, exam = _setup(tmp_path)
    controller._write_score_csv(exam=exam, student_id="anna", task_code="2A", points=0.75, max_points=4.0)
    assert _save(controller, exam, "0,75") and not errors
    assert not _save(controller, exam, "1,25")


def test_an_unreadable_point_step_is_reported_never_silently_the_default(tmp_path, errors, monkeypatch):
    controller, exam = _setup(tmp_path)

    def unreadable():
        raise ValueError("Der kleinste Punkteschritt ist nicht lesbar: '0,3'.")

    monkeypatch.setattr(controller._app, "point_step", unreadable, raising=False)
    assert not _save(controller, exam, "1,5")
    assert "nicht lesbar" in errors[-1] and "Einstellungen → Bewertung" in errors[-1]


def test_emptied_field_makes_the_task_unscored_again_with_undo_and_redo(tmp_path, errors):
    controller, exam = _setup(tmp_path)
    exam.tasks.append(TaskDefinition("2B", "2B", 3.0))
    assert _save(controller, exam, "3") and _save(controller, exam, "1", code="2B")

    assert _save(controller, exam, "")
    assert controller._deps.score_repository.load_scores(exam=exam) == {"anna": {"2B": 1.0}}  # never a silent 0
    assert controller.load_saved_points(exam=exam, student_id="anna", task_code="2A") is None
    assert controller._app.status == "Punkte entfernt: 2A ist wieder unbewertet"

    assert controller.undo() is True
    assert controller._deps.score_repository.load_scores(exam=exam)["anna"]["2A"] == 3.0
    assert controller.redo() is True
    assert "2A" not in controller._deps.score_repository.load_scores(exam=exam)["anna"]
