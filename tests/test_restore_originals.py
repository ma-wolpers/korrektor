"""„Originale wiederherstellen“: PDFs and exam data go back together, also after a restart (synthetic data, no window)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import fitz
import pytest
from bw_gui.files import FileLockedError
from test_scan_workshop_apply import _apply, _edit_a, _edit_b, _FakeApp, _setup, _state, dialogs  # noqa: F401  (fixture)
from tk_test_support import build_pdf, pdf_texts

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.adapters.gui.ui_intent_controller_restore import RestoreRefused
from korrektor.core.domain.exam_import_plan import plan_exam_import
from korrektor.core.domain.models import PdfAnnotation, PersonTaskCompletion, RegionAssignment, RegionBox, TaskDefinition
from korrektor.core.domain.pdf_split_naming import PlannedSplitFile
from korrektor.infrastructure.pdf import pdf_replacement as replacement_module
from korrektor.infrastructure.pdf.pdf_replacement import BACKUP_DIR_NAME

ORIGINAL = (["A 1", "A 2", "A 3"], ["B 1", "B 2"])
AFTER_A = (["A 3", "A 1"], ["B 2"])
AFTER_B = (["A 1", "A 3"], ["B 2"])


class _Run:
    """One exam folder; every access starts a fresh program, so nothing lives in the undo history."""

    def __init__(self, tmp_path: Path) -> None:
        self.base = tmp_path / "base"
        self.controller, _exam, self.folder, self.exam_file = _setup(tmp_path)

    def restart(self) -> UiIntentController:
        self.controller = UiIntentController(app=_FakeApp(), deps=build_gui_dependencies(self.base))
        assert not self.controller.can_undo()
        return self.controller

    @property
    def exam(self):
        return self.controller._deps.exam_repository.load_exam(self.exam_file)

    def save(self, change) -> None:
        exam = self.exam
        change(exam)
        self.controller._deps.exam_repository.save_exam(exam)

    def apply(self, edit) -> None:
        assert _apply(self.controller, self.exam, edit) is not None

    def points(self):
        return self.controller.restore_points(exam=self.exam)

    def plan(self, index: int = 0):
        return self.controller.plan_restore(exam=self.exam, points=self.points()[index:])

    def restore(self, index: int = 0):
        return self.controller.restore_immediate(exam=self.exam, plan=self.plan(index))

    def pages(self) -> list[int]:
        return [student.pdf_page_count for student in self.exam.students]


@pytest.fixture
def run(tmp_path, dialogs):  # noqa: F811
    return _Run(tmp_path)


def test_one_step_comes_back_after_a_restart_and_can_be_undone(run):
    before = run.exam
    run.apply(_edit_a)
    run.restart()

    assert [point.description for point in run.points()] == ["Scan-Werkstatt: 2 PDF(s) geändert"]
    plan = run.plan()
    assert plan.names == ("Anna", "Ben") and plan.lost == ()
    assert run.controller.restore_immediate(exam=run.exam, plan=plan) is not None
    assert _state(run.folder) == ORIGINAL and run.pages() == [3, 2]
    assert run.exam.pdf_annotations == before.pdf_annotations
    assert not list(run.folder.glob("*.tmp.pdf"))

    assert run.controller.undo()
    assert _state(run.folder) == AFTER_A and run.pages() == [2, 1]
    assert run.controller.redo()
    assert _state(run.folder) == ORIGINAL and run.pages() == [3, 2]


def test_of_two_steps_each_state_can_be_reached_and_the_state_of_today_too(run):
    run.apply(_edit_a)
    run.apply(_edit_b)
    run.restart()
    assert len(run.points()) == 2
    run.restore(0)
    assert _state(run.folder) == ORIGINAL
    run.restart()
    run.restore(2)  # the restore is a step itself: its state before is the one with both changes
    assert _state(run.folder) == AFTER_B and run.pages() == [2, 1]
    run.restart()
    run.restore(1)
    assert _state(run.folder) == AFTER_A


def test_a_step_taken_back_is_not_offered_until_it_is_redone(run):
    run.apply(_edit_a)
    run.controller.undo()
    assert run.points() == []
    run.controller.redo()
    assert len(run.points()) == 1


def test_a_failed_step_leaves_no_restore_point(run, monkeypatch):
    monkeypatch.setattr(run.controller._deps.exam_repository, "save_exam", lambda _exam: (_ for _ in ()).throw(OSError("voll")))
    assert _apply(run.controller, run.exam, _edit_a) is None
    assert not list((run.folder / BACKUP_DIR_NAME).rglob("*.json")) and _state(run.folder) == ORIGINAL


@pytest.mark.parametrize("keep_backups", [True, False])
def test_originals_put_back_by_hand_get_their_exam_data_back(run, keep_backups):
    run.apply(_edit_a)
    for backup in list((run.folder / BACKUP_DIR_NAME).rglob("*_roh.pdf")):
        target = run.folder / f"{backup.name[1:-len('_roh.pdf')]}.pdf"
        target.write_bytes(backup.read_bytes())
        if not keep_backups:
            backup.unlink()
    run.restart()
    run.restore()
    assert _state(run.folder) == ORIGINAL and run.pages() == [3, 2]


def test_a_damaged_backup_is_refused_by_name(run):
    run.apply(_edit_a)
    build_pdf(next((run.folder / BACKUP_DIR_NAME).rglob(".b_roh.pdf")), 2, "kaputt")
    with pytest.raises(RestoreRefused, match="Ben") as info:
        run.restart() and run.plan()
    assert "Anna" not in str(info.value)


def test_a_failure_in_the_middle_changes_nothing(run, dialogs, monkeypatch):  # noqa: F811
    run.apply(_edit_a)
    run.restart()
    plan, before, real_move = run.plan(), run.exam_file.read_bytes(), replacement_module.move

    def flaky_move(source, destination, **kwargs):
        if Path(source).name == "b.korrektor.tmp.pdf":
            raise FileLockedError("gesperrt", path=Path(source))
        return real_move(source, destination, **kwargs)

    monkeypatch.setattr(replacement_module, "move", flaky_move)
    assert run.controller.restore_immediate(exam=run.exam, plan=plan) is None
    assert "gesperrt" in dialogs["errors"][0] and "nichts verändert" in dialogs["errors"][0]
    assert _state(run.folder) == AFTER_A and run.exam_file.read_bytes() == before
    assert not list(run.folder.glob("*.tmp.pdf")) and len(run.points()) == 1


def _region(region_id, code, pdf="", page=1):
    return RegionAssignment(region_id, pdf, page, RegionBox(0, 0, 300, 300), [code], [region_id.upper()], is_read_complete=True)


def test_bereiche_drawn_since_are_named_and_go_but_exam_details_stay(run):
    run.apply(_edit_a)

    def zuschnitt(exam):
        exam.regions, exam.tasks = [_region("a", "1A")], [TaskDefinition("1A", "1A", 4.0)]
        exam.school_class = "10a"

    run.save(zuschnitt)
    run.restart()
    assert run.plan().lost == ("Bereich A (1A)", "Aufgabe 1A")
    run.restore()
    assert (run.exam.regions, run.exam.tasks, run.exam.school_class) == ([], [], "10a")


@pytest.mark.parametrize("kind", ["Punkte", "Markierungen", "Kommentare", "Fertig-Status", "Abhakeliste"])
def test_anything_corrected_since_refuses_the_restore(run, kind):
    run.save(lambda exam: (setattr(exam, "regions", [_region("a", "1A")]), setattr(exam, "tasks", [TaskDefinition("1A", "1A", 4.0)])))
    run.apply(_edit_a)

    def correct(exam):
        if kind == "Markierungen":
            exam.pdf_annotations.append(PdfAnnotation("m2", "b.pdf", 1, "symbol", "✓", "#ff0000", 5.0, 6.0))
        elif kind == "Kommentare":
            exam.task_comments["b"] = {"1A": "gut"}
        elif kind == "Fertig-Status":
            exam.person_task_completions.append(PersonTaskCompletion("b", "1A"))
        elif kind == "Abhakeliste":
            exam.expectation_ticks["b"] = {"1A": [0]}

    if kind == "Punkte":
        run.controller._deps.score_repository.save_score(exam=run.exam, student_id="b", task_code="1A", points=2.0, max_points=4.0)
    else:
        run.save(correct)
    run.restart()
    with pytest.raises(RestoreRefused) as info:
        run.plan()
    assert f"Ben: {kind}" in str(info.value) and "Anna" not in str(info.value)


def test_points_entered_before_the_step_do_not_hinder_and_are_not_touched(run):
    run.save(lambda exam: (setattr(exam, "regions", [_region("a", "1A")]), setattr(exam, "tasks", [TaskDefinition("1A", "1A", 4.0)])))
    run.controller._deps.score_repository.save_score(exam=run.exam, student_id="b", task_code="1A", points=2.0, max_points=4.0)
    csv_before = next(run.folder.glob("*.csv")).read_bytes()
    run.apply(_edit_a)
    run.restart()
    assert run.restore() is not None
    assert next(run.folder.glob("*.csv")).read_bytes() == csv_before


def test_names_changed_since_stay_even_if_two_persons_swapped_them(run):
    run.apply(_edit_a)
    assert run.controller.rename_students_immediate(exam=run.exam, name_by_student_id={"a": "b", "b": "a"}) is not None
    run.restart()
    run.restore()
    by_id = {student.student_id: student for student in run.exam.students}
    assert [(by_id[key].display_name, by_id[key].pdf_filename) for key in ("a", "b")] == [("b", "b.pdf"), ("a", "a.pdf")]
    assert (pdf_texts(run.folder / "b.pdf"), pdf_texts(run.folder / "a.pdf")) == ORIGINAL
    assert run.exam.pdf_annotations[0].student_pdf == "b.pdf"


def test_persons_who_came_or_went_since_are_no_problem(run):
    run.apply(_edit_a)
    build_pdf(run.folder / "c.pdf", 4, "C")
    assert run.controller.add_submissions_immediate(exam=run.exam) is not None
    assert run.controller.delete_submissions_immediate(exam=run.exam, student_ids=["b"]) is not None
    run.restart()
    assert run.plan().names == ("Anna",)
    run.restore()
    assert [(student.student_id, student.pdf_page_count) for student in run.exam.students] == [("a", 3), ("c", 4)]
    assert pdf_texts(run.folder / "a.pdf") == ORIGINAL[0] and len(pdf_texts(run.folder / "c.pdf")) == 4
    assert not (run.folder / "b.pdf").exists()


def test_a_nachscan_in_between_is_a_state_of_its_own(run, tmp_path):
    run.apply(_edit_a)
    extra = fitz.open(build_pdf(tmp_path / "extra.pdf", 1, "Nachscan"))
    plan = plan_exam_import(run.exam, [PlannedSplitFile("Anna.pdf", "Anna", ((1, 1),))])
    run.controller.import_split_into_exam_immediate(exam=run.exam, document=extra, plan=plan)
    extra.close()
    run.apply(_edit_b)
    assert run.pages() == [3, 1]
    run.restart()
    run.restore(1)
    assert _state(run.folder) == AFTER_A
    run.restore(0)
    assert _state(run.folder) == ORIGINAL and run.pages() == [3, 2]


def test_a_missing_page_entered_since_is_named(run):
    run.apply(_edit_a)
    run.save(lambda exam: exam.students.__setitem__(0, replace(exam.students[0], missing_pages=(2,))))
    run.restart()
    assert run.plan().lost == ("Anna: eingetragene fehlende Seite 2",)


def test_a_stand_of_another_exam_or_a_broken_file_is_not_offered(run):
    run.apply(_edit_a)
    run.save(lambda exam: setattr(exam, "exam_id", "neu"))
    assert run.points() == []
    run.save(lambda exam: setattr(exam, "exam_id", "scan"))
    assert len(run.points()) == 1
    next((run.folder / BACKUP_DIR_NAME).rglob("stand.json")).write_text("{", encoding="utf-8")
    assert run.points() == []


def test_a_pdf_that_does_not_fit_the_state_is_refused(run):
    run.apply(lambda session: session.move_page(1))  # only Anna
    build_pdf(run.folder / "b.pdf", 5, "fremd")
    run.restart()
    with pytest.raises(RestoreRefused, match="Ben: Die PDF hat 5 Seiten, erwartet sind 2"):
        run.plan()
