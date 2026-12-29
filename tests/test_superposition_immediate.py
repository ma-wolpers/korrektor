"""`apply_live_value_immediate` (Korrektur-Schritt 2: Werte einfügen) and `refresh_live_contents` (synthetic data)."""

from pathlib import Path

import pytest

from app_fake import AppWithoutOpenExam

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui import ui_intent_controller as uic_module
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.grading_scale import SCALE_TYPE_SCHOOL_1_6, GradeThreshold, GradingScale
from korrektor.core.domain.mark_transform import Orientation
from korrektor.core.domain.models import ExamProject, LiveValue, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso


@pytest.fixture(autouse=True)
def _no_real_dialogs(monkeypatch: pytest.MonkeyPatch) -> None:
    """Prevent showerror/showinfo from opening a real (blocking) Tk dialog."""
    monkeypatch.setattr(uic_module.messagebox, "showerror", lambda *args, **kwargs: None)
    monkeypatch.setattr(uic_module.messagebox, "showinfo", lambda *args, **kwargs: None)


class _FakeApp(AppWithoutOpenExam):
    def __init__(self) -> None:
        self.status_messages: list[str] = []

    def set_status(self, text: str) -> None:
        self.status_messages.append(text)

    def render_overview_rows(self, rows) -> None:
        pass

    def sync_current_exam_from_repository(self) -> None:
        pass

    def refresh_exam_content_in_place(self) -> None:
        pass


def _build_exam(exam_folder: Path) -> ExamProject:
    now = utc_now_iso()
    return ExamProject(
        exam_id="exam-1",
        exam_name="Mathe",
        folder_path=str(exam_folder),
        created_at=now,
        updated_at=now,
        standard_page_count=1,
        students=[
            StudentExam(student_id="alice", display_name="Alice", pdf_filename="Alice.pdf", pdf_page_count=1),
            StudentExam(student_id="bob", display_name="Bob", pdf_filename="Bob.pdf", pdf_page_count=1),
        ],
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
    )


def _setup(tmp_path: Path) -> tuple[UiIntentController, ExamProject]:
    exam_folder = tmp_path / "exam"
    exam_folder.mkdir()
    deps = build_gui_dependencies(tmp_path / "repo")
    app = _FakeApp()
    controller = UiIntentController(app=app, deps=deps)
    exam = _build_exam(exam_folder)
    controller._deps.exam_repository.save_exam(exam)
    return controller, exam


def _reload(controller: UiIntentController) -> ExamProject:
    return controller._deps.exam_repository.load_exam(controller._deps.exam_repository.exam_file_for_id("exam-1"))


def _score(controller, exam, student_id: str, points: float, code: str = "1A") -> None:
    controller._deps.score_repository.save_score(exam=exam, student_id=student_id, task_code=code, points=points, max_points=10.0)


def _place(controller, exam, value: LiveValue, student_ids=("alice", "bob"), page_number: int = 1, x: float = 10.0, y: float = 10.0):
    return controller.apply_live_value_immediate(
        exam=exam, value=value, page_number=page_number, student_ids=list(student_ids),
        look={"color_hex": "#d62828", "font_size": 14.0}, x=x, y=y,
    )


def test_points_are_personalized_page_marks_in_one_sync_group(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _score(controller, exam, "alice", 8.0)
    _score(controller, exam, "bob", 5.0)

    updated = _place(controller, exam, LiveValue("points", ("1A",)), x=150.0, y=250.0)

    assert updated is not None
    by_pdf = {a.student_pdf: a for a in updated.pdf_annotations}
    assert (by_pdf["Alice.pdf"].content, by_pdf["Bob.pdf"].content) == ("8", "5")
    assert by_pdf["Alice.pdf"].sync_group_id == by_pdf["Bob.pdf"].sync_group_id
    assert by_pdf["Alice.pdf"].x == by_pdf["Bob.pdf"].x == 150.0  # outside every region: a page mark needs none
    assert all(a.page_level and a.region_id == "" and a.task_code == "" for a in by_pdf.values())


def test_inserting_is_one_undoable_action(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _score(controller, exam, "alice", 8.0)
    _score(controller, exam, "bob", 5.0)

    _place(controller, exam, LiveValue("points", ("1A",)))
    assert len(_reload(controller).pdf_annotations) == 2

    assert controller.undo() is True
    assert len(_reload(controller).pdf_annotations) == 0

    assert controller.redo() is True
    assert len(_reload(controller).pdf_annotations) == 2


def test_rejects_entirely_when_one_student_misses_points(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _score(controller, exam, "alice", 8.0)  # Bob has no recorded points for 1A.

    assert _place(controller, exam, LiveValue("points", ("1A",))) is None
    assert len(_reload(controller).pdf_annotations) == 0


def test_style_change_never_touches_personalized_content(tmp_path: Path) -> None:
    """Meilenstein 3 invariant: sync-group style propagation must never overwrite personalized content."""
    controller, exam = _setup(tmp_path)
    _score(controller, exam, "alice", 8.0)
    _score(controller, exam, "bob", 5.0)

    updated = _place(controller, exam, LiveValue("points", ("1A",)))
    assert updated is not None
    alice_annotation_id = next(a.annotation_id for a in updated.pdf_annotations if a.student_pdf == "Alice.pdf")

    resized = controller.resize_annotations_immediate(exam=updated, annotation_ids=[alice_annotation_id], delta=4.0)
    assert resized is not None
    resized = controller.reorient_annotations_immediate(exam=resized, annotation_ids=[alice_annotation_id], change=lambda _old: Orientation(90.0, True))
    by_pdf = {a.student_pdf: a for a in resized.pdf_annotations}
    assert {(a.rotation_deg, a.mirrored) for a in by_pdf.values()} == {(90.0, True)}
    assert by_pdf["Alice.pdf"].font_size == by_pdf["Bob.pdf"].font_size == 18.0
    assert (by_pdf["Alice.pdf"].content, by_pdf["Bob.pdf"].content) == ("8", "5")


def _assign_scale(controller: UiIntentController, exam: ExamProject) -> None:
    scale = GradingScale(
        scale_id="",
        name="Mathe 8",
        subject="Mathe",
        year="8",
        school="Musterschule",
        scale_type=SCALE_TYPE_SCHOOL_1_6,
        thresholds=[GradeThreshold(min_percent=80.0, grade_label="1"), GradeThreshold(min_percent=50.0, grade_label="2")],
    )
    saved = controller.save_grading_scale_immediate(scale=scale)
    controller.assign_grading_scale_immediate(exam=exam, scale_id=saved.scale_id)


def test_grade_requires_an_assigned_scale(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _score(controller, exam, "alice", 8.0)

    assert _place(controller, exam, LiveValue("grade"), student_ids=["alice"]) is None


def test_grade_is_personalized(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _assign_scale(controller, exam)
    _score(controller, exam, "alice", 9.0)
    _score(controller, exam, "bob", 6.0)

    updated = _place(controller, exam, LiveValue("grade"))

    by_pdf = {a.student_pdf: a for a in updated.pdf_annotations}
    assert (by_pdf["Alice.pdf"].content, by_pdf["Bob.pdf"].content) == ("1", "2")


def test_grade_rejects_entirely_when_one_student_is_below_the_lowest_threshold(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _assign_scale(controller, exam)
    _score(controller, exam, "alice", 9.0)
    _score(controller, exam, "bob", 1.0)

    assert _place(controller, exam, LiveValue("grade")) is None
    assert len(_reload(controller).pdf_annotations) == 0


def test_grade_is_exam_wide_like_the_auswertung(tmp_path: Path) -> None:
    """Alice: 10/10 in 1A, 2/10 in 2A -> 60 % -> "2", exactly the Auswertung's grade (never a per-region "1")."""
    controller, exam = _setup(tmp_path)
    exam.tasks.append(TaskDefinition(code="2A", name="2A", max_points=10.0))
    exam.regions.append(RegionAssignment("r-b", "", 1, RegionBox(0, 100, 100, 200), ["2A"], ["B"], is_read_complete=True))
    controller._deps.exam_repository.save_exam(exam)
    exam = _reload(controller)
    _assign_scale(controller, exam)
    _score(controller, exam, "alice", 10.0)
    _score(controller, exam, "alice", 2.0, code="2A")

    updated = _place(controller, exam, LiveValue("grade"), student_ids=["alice"])

    placed = next(a for a in updated.pdf_annotations if a.student_pdf == "Alice.pdf")
    result = controller.compute_student_result_for_exam(exam=updated, student_id="alice", scores=controller._deps.score_repository.load_scores(exam=updated))
    assert placed.content == "2" == result.grade_label


def test_points_show_the_maximum_only_when_requested(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _score(controller, exam, "alice", 8.0)

    plain = _place(controller, exam, LiveValue("points", ("1A",)), student_ids=["alice"])
    with_max = _place(controller, plain, LiveValue("points", ("1A",), True), student_ids=["alice"])

    assert [a.content for a in with_max.pdf_annotations] == ["8", "8/10"]


@pytest.mark.parametrize("kind", ["points", "percent", "grade"])
def test_every_kind_rejects_a_page_one_student_does_not_have(tmp_path: Path, kind: str) -> None:
    controller, exam = _setup(tmp_path)
    _assign_scale(controller, exam)
    exam.students[0].pdf_page_count = 2  # Alice has 2 pages, Bob keeps 1
    controller._deps.exam_repository.save_exam(exam)
    _score(controller, exam, "alice", 9.0)
    _score(controller, exam, "bob", 9.0)

    assert _place(controller, exam, LiveValue(kind, ("1A",) if kind != "grade" else ()), page_number=2) is None
    assert len(_reload(controller).pdf_annotations) == 0


def test_places_on_a_page_without_any_region_when_everyone_has_it(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    _assign_scale(controller, exam)
    exam.students[0].pdf_page_count = 2
    exam.students[1].pdf_page_count = 2
    controller._deps.exam_repository.save_exam(exam)
    _score(controller, exam, "alice", 9.0)
    _score(controller, exam, "bob", 9.0)

    updated = _place(controller, exam, LiveValue("grade"), page_number=2)

    assert [(a.page_number, a.page_level) for a in updated.pdf_annotations] == [(2, True), (2, True)]


def _whole_task_exam(controller: UiIntentController, exam: ExamProject) -> ExamProject:
    """Task 1 = 1A (10 P.) + 1B (4 P., Bonus) + 1C (6 P.); 1A in Bereich r-a, 1B and 1C in r-b."""
    exam.tasks += [TaskDefinition(code="1B", name="1B", max_points=4.0, is_bonus=True), TaskDefinition(code="1C", name="1C", max_points=6.0)]
    exam.regions.append(RegionAssignment(region_id="r-b", student_pdf="", page_number=1, box=RegionBox(0, 100, 100, 200), task_codes=["1B", "1C"], assigned_area_codes=["B"]))
    controller._deps.exam_repository.save_exam(exam)
    exam = _reload(controller)
    for code, points in (("1A", 8.0), ("1B", 2.0), ("1C", 5.0)):
        _score(controller, exam, "alice", points, code=code)
    return exam


def test_points_of_a_whole_task_sum_all_subtasks_and_their_maximum(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam = _whole_task_exam(controller, exam)

    updated = _place(controller, exam, LiveValue("points", ("1A", "1B", "1C"), True), student_ids=["alice"])

    placed = next(a for a in updated.pdf_annotations if a.student_pdf == "Alice.pdf")
    assert placed.content == "15/16"  # bonus 1B counts to the points, not to the maximum
    assert placed.live_value.kind == "points" and placed.live_value.task_codes == ("1A", "1B", "1C")


def test_percent_of_a_task_and_of_the_whole_exam(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam = _whole_task_exam(controller, exam)

    task = _place(controller, exam, LiveValue("percent", ("1C",)), student_ids=["alice"])
    whole = _place(controller, task, LiveValue("percent"), student_ids=["alice"])

    assert [a.content for a in whole.pdf_annotations] == ["83 %", "94 %"]  # 5/6; (8+2+5)/16 = 93.75 %


def test_refresh_brings_every_live_text_to_the_current_points_and_keeps_the_rest(tmp_path: Path) -> None:
    """Points changed after placing: the PDF write-back must write the new value, a missing one keeps the old."""
    controller, exam = _setup(tmp_path)
    _assign_scale(controller, exam)
    exam = _reload(controller)
    _score(controller, exam, "alice", 9.0)
    _score(controller, exam, "bob", 9.0)
    exam = _place(controller, exam, LiveValue("points", ("1A",)), student_ids=["alice"])
    exam = _place(controller, exam, LiveValue("grade"), x=20.0, y=20.0)
    _score(controller, exam, "alice", 6.0)
    controller._deps.score_repository.delete_score(exam=exam, student_id="bob", task_code="1A")

    refreshed, problems = controller.refresh_live_contents(exam=exam)

    alice = sorted(a.content for a in refreshed.pdf_annotations if a.student_pdf == "Alice.pdf")
    assert alice == ["2", "6"]  # points 9 -> 6, grade 1 -> 2
    assert [(a.student_pdf, a.content) for a in _reload(controller).pdf_annotations if a.student_pdf == "Bob.pdf"] == [("Bob.pdf", "1")]
    assert [(a.student_pdf, problem) for a, problem in problems] == [("Bob.pdf", "es fehlt die Bewertung von Aufgabe 1A")]
    assert sorted(a.content for a in _reload(controller).pdf_annotations if a.student_pdf == "Alice.pdf") == ["2", "6"]


def test_marks_without_a_live_source_load_from_old_files_unchanged(tmp_path: Path) -> None:
    from korrektor.core.domain.models import PdfAnnotation

    raw = {"annotation_id": "a", "student_pdf": "Alice.pdf", "page_number": 1, "annotation_type": "text", "content": "7", "color_hex": "#000000", "x": 1, "y": 2}
    annotation = PdfAnnotation.from_dict(raw)
    assert annotation.live_value is None and PdfAnnotation.from_dict(annotation.to_dict()) == annotation
