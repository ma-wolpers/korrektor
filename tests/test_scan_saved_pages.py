"""Bringing pages of an original back in the Scan-Werkstatt: single pages and a whole Abgabe (synthetic data, no window)."""

from __future__ import annotations

from pathlib import Path

import pytest
from test_scan_workshop_apply import _apply, _edit_a, _setup, _state, dialogs  # noqa: F401  (fixture)
from tk_test_support import build_pdf, pdf_texts

from korrektor.adapters.gui.scan_workshop_session import ScanWorkshopSession
from korrektor.adapters.gui.scan_workshop_texts import page_row
from korrektor.core.domain.models import (
    PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition, UnscoredPage,
)
from korrektor.core.domain.scan_page_order import MissingPage
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoPagePlan
from korrektor.infrastructure.pdf.page_editing import PageEdit, PageSource
from korrektor.infrastructure.pdf.pdf_replacement import BACKUP_DIR_NAME

BACKUP = Path("sicherung.pdf")


def _session(*counts: int, locked: tuple[int, ...] = ()) -> ScanWorkshopSession:
    return ScanWorkshopSession([
        StudentExam(f"p{i}", f"P{i}", f"p{i}.pdf", count, stats_report_appended=i in locked) for i, count in enumerate(counts)
    ])


def _sources(*pages: int) -> list[PageSource]:
    return [PageSource(BACKUP, page) for page in pages]


# --- pending edits --------------------------------------------------------------------


def test_an_appended_page_is_a_page_like_any_other():
    session = _session(2, 2)
    assert session.append_saved(_sources(2))
    state = session.current_state
    assert state.order == [1, 2, 3] and session.position == 3 and session.changed_pdfs() == ["p0.pdf"]
    assert state.page_label(3) == "+2" and state.added_places() == {3}
    session.rotate_by(90)
    session.move_page(-2)
    assert state.order == [3, 1, 2] and state.edit_for(3).rotation_deg == 90
    assert state.page_mapping() == {1: 2, 2: 3} and state.added_places() == {1}


def test_an_appended_page_deleted_again_leaves_nothing_to_apply():
    session = _session(2)
    session.append_saved(_sources(1))
    session.toggle_delete()
    assert session.changed_pdfs() == []


def test_undo_redo_and_discard_never_mix_up_the_pages():
    session = _session(2)
    session.append_saved(_sources(1))
    session.history.undo()
    assert session.current_state.order == [1, 2]
    session.append_saved(_sources(2))
    assert session.current_state.page_label(session.current_page) == "+2"
    session.discard()
    assert session.changed_pdfs() == []
    session.history.undo()
    assert session.current_state.page_label(session.current_state.order[-1]) == "+2"


def test_resetting_replaces_order_edits_and_grundseiten_and_can_be_undone():
    session = _session(2, 2)
    session.apply_auto_plan({f"p{i}.pdf": AutoPagePlan([2, 1], {1: PageEdit(rotation_deg=3)}, {1: 2, 2: 1}, {1: "unsicher"}) for i in (0, 1)}, 2)
    assert session.replace_by_saved(_sources(1, 2, 3), (2,))
    state = session.current_state
    assert [None if isinstance(page, MissingPage) else state.page_label(page) for page in state.order] == ["+1", None, "+2", "+3"]
    assert state.page_mapping() == {1: None, 2: None} and state.missing_places() == (2,) and state.edits == {}
    assert "p0.pdf" not in session.slot_of and "p0.pdf" not in session.notes and session.slot_of["p1.pdf"]
    session.rotate_by(5)
    assert session.states["p1.pdf"].edits == {1: PageEdit(rotation_deg=3)}  # the others do not turn along
    session.history.undo()
    session.history.undo()
    assert session.current_state.order == [2, 1] and session.slot_of["p0.pdf"] == {1: 2, 2: 1}


def test_nothing_comes_back_for_a_locked_person_or_in_the_superseite():
    session = _session(2, 2, locked=(0,))
    assert not session.append_saved(_sources(1)) and not session.replace_by_saved(_sources(1), ())
    session.go_student(1)
    session.set_superpage(True)
    assert not session.append_saved(_sources(1)) and session.changed_pdfs() == []


def test_the_page_list_names_where_the_page_is_from():
    assert page_row(3, "+2", PageEdit(rotation_deg=1), None, "", from_backup=True)[1::4] == ("+2", "aus Original · geändert")


# --- applying -------------------------------------------------------------------------


@pytest.fixture
def exam_run(tmp_path, dialogs):  # noqa: F811
    controller, exam, folder, exam_file = _setup(tmp_path)

    class Run:
        """The exam after `_edit_a`: Anna has lost page 2 (now "A 3", "A 1"), Ben page 1."""

        def __init__(self) -> None:
            self.controller, self.folder, self.dialogs = controller, folder, dialogs
            assert _apply(controller, exam, _edit_a) is not None

        @property
        def exam(self):
            return controller._deps.exam_repository.load_exam(exam_file)

        def save(self, change) -> None:
            changed = self.exam
            change(changed)
            controller._deps.exam_repository.save_exam(changed)

        def versions(self, student_id="a"):
            return controller.saved_versions(exam=self.exam, student_id=student_id)

        def plan(self, edit):
            session = ScanWorkshopSession(self.exam.students)
            edit(session)
            return controller.plan_scan_workshop_apply(exam=self.exam, states={pdf: session.states[pdf] for pdf in session.changed_pdfs()})

        def reset(self, student_id="a"):
            version = self.versions(student_id)[0]

            def edit(session):
                session.go_student(["a", "b"].index(student_id))
                session.replace_by_saved(version.pages, version.missing_pages)

            return edit

    return Run()


def _mark(mark_id, page, pdf="a.pdf", region=""):
    return PdfAnnotation(mark_id, pdf, page, "symbol", "✓", "#ff0000", 50.0, 60.0, region_id=region)


def _region(region_id, page, pdf=""):
    return RegionAssignment(region_id, pdf, page, RegionBox(0, 0, 300, 300), ["1A"], [region_id.upper()], is_read_complete=True)


def test_a_deleted_page_comes_back_and_the_marks_of_the_others_stay(exam_run):
    page = exam_run.versions()[0].pages[1]
    updated = _apply(exam_run.controller, exam_run.exam, lambda session: session.append_saved([page]))
    assert _state(exam_run.folder) == (["A 3", "A 1", "A 2"], ["B 2"])
    assert [student.pdf_page_count for student in updated.students] == [3, 1]
    assert [mark.page_number for mark in updated.pdf_annotations] == [1]

    assert exam_run.controller.undo()
    assert pdf_texts(exam_run.folder / "a.pdf") == ["A 3", "A 1"]
    assert exam_run.controller.redo()
    assert pdf_texts(exam_run.folder / "a.pdf") == ["A 3", "A 1", "A 2"]


def test_a_reset_abgabe_loses_its_own_bereiche_and_marks_and_only_those(exam_run):
    def zuschnitt(exam):
        exam.regions, exam.tasks = [_region("s", 1), _region("e", 2, "a.pdf")], [TaskDefinition("1A", "1A", 4.0)]
        exam.pdf_annotations = [_mark("m1", 1, region="s"), _mark("m2", 1, "b.pdf", region="s")]
        exam.unscored_pages = [UnscoredPage("a.pdf", 2)]
        exam.task_comments = {"a": {"1A": "gut"}}

    exam_run.save(zuschnitt)
    exam_run.controller._deps.score_repository.save_score(exam=exam_run.exam, student_id="a", task_code="1A", points=2.0, max_points=4.0)
    remap = exam_run.plan(exam_run.reset())
    assert list(remap.moved_pages) == ["a"]  # points stay with their task, the confirmation asks to check them
    assert sorted(remap.dropped) == [
        "Anna: Einzelseiten-Bereich E auf Seite 2 (ersetzt)", "Anna: Symbol „✓“ auf Seite 1 (ersetzt)", "Anna: „ohne Bewertung“ auf Seite 2 (ersetzt)",
    ]
    updated = _apply(exam_run.controller, exam_run.exam, exam_run.reset())
    assert _state(exam_run.folder) == (["A 1", "A 2", "A 3"], ["B 2"])
    assert [region.region_id for region in updated.regions] == ["s"] and [mark.annotation_id for mark in updated.pdf_annotations] == ["m2"]
    assert updated.unscored_pages == [] and updated.task_comments == {"a": {"1A": "gut"}}
    assert exam_run.controller._deps.score_repository.load_scores(exam=updated)["a"] == {"1A": 2.0}


def test_resetting_everyone_keeps_the_shared_bereiche(exam_run):
    exam_run.save(lambda exam: (setattr(exam, "regions", [_region("s", 1)]), setattr(exam, "tasks", [TaskDefinition("1A", "1A", 4.0)])))

    def both(session):
        exam_run.reset("a")(session)
        session.student_index = 0
        exam_run.reset("b")(session)

    remap = exam_run.plan(both)
    assert [(region.region_id, region.page_number) for region in remap.exam.regions] == [("s", 1)] and remap.followed == ()


def test_a_reset_that_leaves_a_shared_bereich_without_page_is_refused_with_the_way_out(exam_run):
    build_pdf(exam_run.folder / "c.pdf", 1, "C")
    exam_run.save(lambda exam: exam.students.append(StudentExam("c", "Cem", "c.pdf", 1)))

    def third_page(session):
        session.go_student(2)
        session.insert_missing()

    assert _apply(exam_run.controller, exam_run.exam, third_page) is not None  # Cem: page 1 is missing, his sheet is page 2
    exam_run.save(lambda exam: exam.students.__setitem__(1, StudentExam("b", "Ben", "b.pdf", 1, missing_pages=(2,))))
    exam_run.save(lambda exam: (setattr(exam, "regions", [_region("s", 2)]), setattr(exam, "tasks", [TaskDefinition("1A", "1A", 4.0)])))

    def reset_cem(session):
        version = exam_run.versions("c")[0]
        session.go_student(2)
        session.replace_by_saved(version.pages, version.missing_pages)

    with pytest.raises(ValueError, match="(?s)Cem nicht hat.*Fehlende Seite"):
        exam_run.plan(reset_cem)


def test_a_backup_that_vanished_changes_nothing(exam_run):
    page = exam_run.versions()[0].pages[1]
    page.path.unlink()
    assert _apply(exam_run.controller, exam_run.exam, lambda session: session.append_saved([page])) is None
    assert "nichts verändert" in exam_run.dialogs["errors"][0] and _state(exam_run.folder) == (["A 3", "A 1"], ["B 2"])
    assert not list(exam_run.folder.glob("*.tmp.pdf"))


# --- which versions there are ------------------------------------------------------------


def test_versions_are_the_original_and_every_later_state_once(exam_run):
    assert [(version.untouched, len(version.pages)) for version in exam_run.versions()] == [(True, 3)]
    _apply(exam_run.controller, exam_run.exam, lambda session: session.move_page(1))
    _apply(exam_run.controller, exam_run.exam, exam_run.reset())
    assert [(version.untouched, len(version.pages)) for version in exam_run.versions()] == [(True, 3), (False, 2), (False, 2)]
    assert len(exam_run.versions("b")) == 1 and exam_run.versions("fremd") == []


def test_a_damaged_backup_is_left_out_and_the_next_is_not_called_untouched(exam_run):
    _apply(exam_run.controller, exam_run.exam, lambda session: session.move_page(1))
    oldest = min((exam_run.folder / BACKUP_DIR_NAME).iterdir(), key=lambda folder: (folder / "stand.json").stat().st_mtime_ns)
    build_pdf(oldest / "roh" / ".a_roh.pdf", 2, "kaputt")
    assert [(version.untouched, len(version.pages)) for version in exam_run.versions()] == [(False, 2)]
