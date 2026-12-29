from pathlib import Path

import pytest

from app_fake import AppWithoutOpenExam

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui import ui_intent_controller as uic_module
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.mark_transform import Orientation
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
    """Prevent showerror/showinfo from opening a real (blocking) Tk dialog.

    `_save_annotation_mutation_immediate` calls `messagebox.showerror` on
    save failure (same pattern as `rename_students_immediate`); `messagebox`
    is one shared `MessageDialogService` instance re-imported by every
    `ui_intent_controller_*.py` module, so patching the attribute here via
    any one of those imports (here `uic_module`) affects all of them.
    """
    monkeypatch.setattr(uic_module.messagebox, "showerror", lambda *args, **kwargs: None)
    monkeypatch.setattr(uic_module.messagebox, "showinfo", lambda *args, **kwargs: None)


class _FakeApp(AppWithoutOpenExam):
    def __init__(self) -> None:
        self.status_messages: list[str] = []

    def set_status(self, text: str) -> None:
        self.status_messages.append(text)

    def invalidate_doc_cache(self, pdf_filenames) -> None:
        pass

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
        tasks=[TaskDefinition(code="1A", name="1a", max_points=5.0)],
    )


def _setup(tmp_path: Path) -> tuple[UiIntentController, ExamProject]:
    exam_folder = tmp_path / "exam"
    exam_folder.mkdir()
    deps = build_gui_dependencies(tmp_path / "app_data")
    app = _FakeApp()
    controller = UiIntentController(app=app, deps=deps)
    exam = _build_exam(exam_folder)
    controller._deps.exam_repository.save_exam(exam)
    return controller, exam


def _reload(controller: UiIntentController) -> ExamProject:
    return controller._deps.exam_repository.load_exam(controller._deps.exam_repository.exam_file_for_id("exam-1"))


def _annotation(**overrides) -> PdfAnnotation:
    base = dict(
        annotation_id="ann-1",
        student_pdf="Alice.pdf",
        page_number=1,
        annotation_type="symbol",
        content="✓",
        color_hex="#d62828",
        x=10.0,
        y=20.0,
        task_code="1a",
        region_id="r-a",
        font_size=20.0,
        rotation_deg=0.0,
    )
    base.update(overrides)
    return PdfAnnotation(**base)


def test_place_annotations_immediate_persists_and_is_undoable(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)

    updated = controller.place_annotations_immediate(exam=exam, annotations=[_annotation()])
    assert updated is not None
    assert len(_reload(controller).pdf_annotations) == 1

    assert controller.undo() is True
    assert len(_reload(controller).pdf_annotations) == 0

    assert controller.redo() is True
    assert len(_reload(controller).pdf_annotations) == 1


def test_delete_annotations_immediate_removes_whole_sync_group_as_one_action(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [
        _annotation(annotation_id="ann-1", student_pdf="Alice.pdf", sync_group_id="sg-1"),
        _annotation(annotation_id="ann-2", student_pdf="Bob.pdf", sync_group_id="sg-1"),
    ]
    controller._deps.exam_repository.save_exam(exam)

    updated = controller.delete_annotations_immediate(exam=exam, annotation_ids=["ann-1"], with_groups=True)
    assert updated is not None
    assert len(_reload(controller).pdf_annotations) == 0

    assert controller.undo() is True
    reloaded = _reload(controller)
    assert len(reloaded.pdf_annotations) == 2
    assert {a.annotation_id for a in reloaded.pdf_annotations} == {"ann-1", "ann-2"}


def test_resize_annotations_immediate_resizes_whole_sync_group_as_one_history_action(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [
        _annotation(annotation_id="ann-1", student_pdf="Alice.pdf", sync_group_id="sg-1", font_size=20.0),
        _annotation(annotation_id="ann-2", student_pdf="Bob.pdf", sync_group_id="sg-1", font_size=20.0),
    ]
    controller._deps.exam_repository.save_exam(exam)

    updated = controller.resize_annotations_immediate(exam=exam, annotation_ids=["ann-1"], delta=4.0)
    assert updated is not None
    assert all(a.font_size == 24.0 for a in updated.pdf_annotations)

    # One undo reverts both members together - the group resize is one HistoryAction.
    assert controller.undo() is True
    reloaded = _reload(controller)
    assert all(a.font_size == 20.0 for a in reloaded.pdf_annotations)


def test_reorient_annotations_immediate_is_undoable(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [_annotation(rotation_deg=0.0)]
    controller._deps.exam_repository.save_exam(exam)

    updated = controller.reorient_annotations_immediate(exam=exam, annotation_ids=["ann-1"], change=lambda _old: Orientation(45.0, False))
    assert updated is not None
    assert updated.pdf_annotations[0].rotation_deg == 45.0

    assert controller.undo() is True
    assert _reload(controller).pdf_annotations[0].rotation_deg == 0.0


def _orientations(controller: UiIntentController) -> set[tuple[float, bool]]:
    return {(a.rotation_deg, a.mirrored) for a in _reload(controller).pdf_annotations}


def test_orientation_of_a_sync_group_incl_detached_member_is_one_undo_step(tmp_path: Path) -> None:
    """Rotate, then mirror: every member follows; each step is undone/redone for the whole group."""
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [
        _annotation(annotation_id="ann-1", student_pdf="Alice.pdf", sync_group_id="sg-1"),
        _annotation(annotation_id="ann-2", student_pdf="Bob.pdf", sync_group_id="sg-1", position_detached=True),
    ]
    controller._deps.exam_repository.save_exam(exam)

    rotated = controller.reorient_annotations_immediate(exam=exam, annotation_ids=["ann-1"], change=lambda _old: Orientation(45.0, False))
    controller.reorient_annotations_immediate(exam=rotated, annotation_ids=["ann-2"], change=lambda _old: Orientation(135.0, True))
    assert _orientations(controller) == {(135.0, True)}

    assert controller.undo() is True
    assert _orientations(controller) == {(45.0, False)}
    assert controller.undo() is True
    assert _orientations(controller) == {(0.0, False)}
    assert controller.redo() is True and controller.redo() is True
    assert _orientations(controller) == {(135.0, True)}


def test_restyle_annotations_immediate_is_undoable(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [_annotation(color_hex="#d62828")]
    controller._deps.exam_repository.save_exam(exam)

    updated = controller.restyle_annotations_immediate(exam=exam, annotation_ids=["ann-1"], look={"color_hex": "#2a9d8f"}, description="Farbe")
    assert updated is not None
    assert updated.pdf_annotations[0].color_hex == "#2a9d8f"

    assert controller.undo() is True
    assert _reload(controller).pdf_annotations[0].color_hex == "#d62828"


def test_commit_annotation_gesture_immediate_uses_drag_start_snapshot_not_current_state(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [_annotation(x=10.0, y=20.0)]
    controller._deps.exam_repository.save_exam(exam)

    # Snapshot taken at drag start, before the live-preview mutation below -
    # this is the exact ordering that fixes the Meilenstein-0.2 bug (a
    # post-mutation "before" snapshot makes undo a no-op).
    before_payload = exam.to_dict()
    exam.pdf_annotations[0].x = 99.0
    exam.pdf_annotations[0].y = 88.0

    updated = controller.commit_annotation_gesture_immediate(exam=exam, before_payload=before_payload, description="Markierung verschoben")
    assert updated is not None
    assert (updated.pdf_annotations[0].x, updated.pdf_annotations[0].y) == (99.0, 88.0)

    assert controller.undo() is True
    reloaded = _reload(controller)
    assert (reloaded.pdf_annotations[0].x, reloaded.pdf_annotations[0].y) == (10.0, 20.0)


def test_failed_move_commit_restores_region_page_and_task_of_a_re_homed_mark(tmp_path: Path) -> None:
    """A drag into another region also changes region/page/task - a failed save must roll all of it back."""
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [_annotation(x=10.0, y=20.0)]
    controller._deps.exam_repository.save_exam(exam)
    before_payload = exam.to_dict()
    mark = exam.pdf_annotations[0]
    mark.x, mark.y, mark.region_id, mark.page_number, mark.task_code = 50.0, 60.0, "r-other", 2, "2A"

    def _boom(*_args, **_kwargs):
        raise OSError("disk full")

    controller._deps.exam_repository.save_exam = _boom  # type: ignore[method-assign]

    assert controller.commit_annotation_gesture_immediate(exam=exam, before_payload=before_payload, description="Markierung verschoben") is None
    restored = exam.pdf_annotations[0]
    assert (restored.x, restored.y, restored.region_id, restored.page_number, restored.task_code) == (10.0, 20.0, "r-a", 1, "1A")
    assert controller.can_undo() is False


def test_enable_and_disable_annotation_sync_immediate_are_each_undoable(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [_annotation(student_pdf="Alice.pdf")]
    controller._deps.exam_repository.save_exam(exam)

    updated = controller.enable_annotation_sync_immediate(
        exam=exam, annotation_id="ann-1", other_student_pdfs=["Bob.pdf"]
    )
    assert updated is not None
    assert len(updated.pdf_annotations) == 2
    sync_group_id = updated.pdf_annotations[0].sync_group_id
    assert sync_group_id
    assert all(a.sync_group_id == sync_group_id for a in updated.pdf_annotations)

    assert controller.undo() is True
    reloaded = _reload(controller)
    assert len(reloaded.pdf_annotations) == 1
    assert reloaded.pdf_annotations[0].sync_group_id == ""

    assert controller.redo() is True
    reloaded = _reload(controller)
    assert len(reloaded.pdf_annotations) == 2

    updated2 = controller.disable_annotation_sync_immediate(exam=reloaded, annotation_id="ann-1")
    assert updated2 is not None
    assert len(updated2.pdf_annotations) == 1
    assert updated2.pdf_annotations[0].sync_group_id == ""

    assert controller.undo() is True
    reloaded = _reload(controller)
    assert len(reloaded.pdf_annotations) == 2


def test_detach_annotation_from_sync_immediate_leaves_other_members_synced(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [
        _annotation(annotation_id="ann-1", student_pdf="Alice.pdf", sync_group_id="sg-1"),
        _annotation(annotation_id="ann-2", student_pdf="Bob.pdf", sync_group_id="sg-1"),
    ]
    controller._deps.exam_repository.save_exam(exam)

    updated = controller.detach_annotation_from_sync_immediate(exam=exam, annotation_id="ann-1")
    assert updated is not None
    by_id = {a.annotation_id: a for a in updated.pdf_annotations}
    assert by_id["ann-1"].sync_group_id == ""
    assert by_id["ann-2"].sync_group_id == "sg-1"

    # A style change now only reaches the still-synced member.
    updated = controller.restyle_annotations_immediate(exam=updated, annotation_ids=["ann-2"], look={"color_hex": "#2a9d8f"}, description="Farbe")
    assert updated is not None
    by_id = {a.annotation_id: a for a in updated.pdf_annotations}
    assert by_id["ann-2"].color_hex == "#2a9d8f"
    assert by_id["ann-1"].color_hex == "#d62828"

    assert controller.undo() is True
    reloaded = _reload(controller)
    by_id = {a.annotation_id: a for a in reloaded.pdf_annotations}
    assert by_id["ann-2"].color_hex == "#d62828"

    assert controller.undo() is True
    reloaded = _reload(controller)
    by_id = {a.annotation_id: a for a in reloaded.pdf_annotations}
    assert by_id["ann-1"].sync_group_id == "sg-1"
    assert by_id["ann-2"].sync_group_id == "sg-1"


def test_detach_annotation_from_sync_immediate_returns_none_when_not_synced(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [_annotation(sync_group_id="")]
    controller._deps.exam_repository.save_exam(exam)

    assert controller.detach_annotation_from_sync_immediate(exam=exam, annotation_id="ann-1") is None
    assert controller.can_undo() is False


def test_annotation_mutation_rolls_back_in_memory_state_when_save_fails(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [_annotation(font_size=20.0)]
    controller._deps.exam_repository.save_exam(exam)

    def _boom(*_args, **_kwargs):
        raise OSError("disk full")

    controller._deps.exam_repository.save_exam = _boom  # type: ignore[method-assign]

    result = controller.resize_annotations_immediate(exam=exam, annotation_ids=["ann-1"], delta=4.0)

    assert result is None
    # The in-memory mutation was rolled back - not left at the failed new value.
    assert exam.pdf_annotations[0].font_size == 20.0
    assert controller.can_undo() is False


def test_delete_annotations_immediate_removes_exactly_these_ids_in_one_action(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [
        _annotation(annotation_id="ann-1", student_pdf="Alice.pdf", sync_group_id="sg-1"),
        _annotation(annotation_id="ann-2", student_pdf="Bob.pdf", sync_group_id="sg-1"),
        _annotation(annotation_id="ann-3", student_pdf="Bob.pdf"),
    ]
    controller._deps.exam_repository.save_exam(exam)

    updated = controller.delete_annotations_immediate(exam=exam, annotation_ids=["ann-1", "ann-3", "missing"], with_groups=False)

    assert updated is not None
    assert [a.annotation_id for a in _reload(controller).pdf_annotations] == ["ann-2"]  # sync group not expanded
    assert controller.undo() is True
    assert {a.annotation_id for a in _reload(controller).pdf_annotations} == {"ann-1", "ann-2", "ann-3"}


def test_several_marks_change_with_their_groups_in_one_step(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [
        _annotation(annotation_id="ann-1", student_pdf="Alice.pdf", sync_group_id="sg-1", font_size=20.0),
        _annotation(annotation_id="ann-2", student_pdf="Bob.pdf", sync_group_id="sg-1", font_size=20.0),
        _annotation(annotation_id="ann-3", student_pdf="Alice.pdf", font_size=95.0),
        _annotation(annotation_id="ann-4", student_pdf="Alice.pdf", font_size=30.0),
    ]
    controller._deps.exam_repository.save_exam(exam)
    chosen = ["ann-1", "ann-3"]

    exam = controller.resize_annotations_immediate(exam=exam, annotation_ids=chosen, delta=4.0)
    assert [mark.font_size for mark in exam.pdf_annotations] == [24.0, 24.0, 96.0, 30.0]  # each from its own size, within the limits
    exam = controller.restyle_annotations_immediate(exam=exam, annotation_ids=chosen, look={"color_hex": "#2a9d8f"}, description="Farbe")
    assert [mark.color_hex == "#2a9d8f" for mark in exam.pdf_annotations] == [True, True, True, False]
    exam = controller.delete_annotations_immediate(exam=exam, annotation_ids=chosen, with_groups=True)
    assert [mark.annotation_id for mark in exam.pdf_annotations] == ["ann-4"]

    for left, sizes in ((4, [24.0, 24.0, 96.0, 30.0]), (4, [24.0, 24.0, 96.0, 30.0]), (4, [20.0, 20.0, 95.0, 30.0])):
        assert controller.undo() is True
        assert len(_reload(controller).pdf_annotations) == left and [mark.font_size for mark in _reload(controller).pdf_annotations] == sizes


def test_every_change_is_taken_back_if_saving_fails(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    exam.pdf_annotations = [
        _annotation(annotation_id="ann-1", student_pdf="Alice.pdf", sync_group_id="sg-1"),
        _annotation(annotation_id="ann-2", student_pdf="Bob.pdf", sync_group_id="sg-1"),
        _annotation(annotation_id="ann-3", student_pdf="Alice.pdf"),
    ]
    controller._deps.exam_repository.save_exam(exam)
    exam = _reload(controller)
    before = [mark.to_dict() for mark in exam.pdf_annotations]

    def _boom(*_args, **_kwargs):
        raise OSError("disk full")

    controller._deps.exam_repository.save_exam = _boom  # type: ignore[method-assign]
    ids = {"annotation_ids": ["ann-1", "ann-3"]}
    attempts = [
        lambda: controller.place_annotations_immediate(exam=exam, annotations=[_annotation(annotation_id="ann-9")]),
        lambda: controller.delete_annotations_immediate(exam=exam, **ids, with_groups=True),
        lambda: controller.restyle_annotations_immediate(exam=exam, **ids, look={"color_hex": "#2a9d8f"}, description="Farbe"),
        lambda: controller.reorient_annotations_immediate(exam=exam, **ids, change=lambda _old: Orientation(45.0, True)),
        lambda: controller.set_annotation_text_immediate(exam=exam, annotation_id="ann-1", text="neu", shift=(1.0, 1.0), box=(0, 0, 500, 500)),
        lambda: controller.enable_annotation_sync_immediate(exam=exam, annotation_id="ann-3", other_student_pdfs=["Bob.pdf"]),
        lambda: controller.disable_annotation_sync_immediate(exam=exam, annotation_id="ann-1"),
        lambda: controller.detach_annotation_from_sync_immediate(exam=exam, annotation_id="ann-1"),
    ]
    for attempt in attempts:
        assert attempt() is None
        assert [mark.to_dict() for mark in exam.pdf_annotations] == before
    assert controller.can_undo() is False


def test_delete_annotations_immediate_without_existing_ids_does_nothing(tmp_path: Path) -> None:
    controller, exam = _setup(tmp_path)
    assert controller.delete_annotations_immediate(exam=exam, annotation_ids=["missing"], with_groups=False) is None
    assert not controller.can_undo()
