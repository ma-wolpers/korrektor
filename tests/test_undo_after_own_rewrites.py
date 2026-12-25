"""Undo/redo of the Scan-Werkstatt after Korrektor wrote the same PDFs again itself (marks, Auswertungsseite)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from test_scan_workshop_apply import _apply, _FakeApp, dialogs  # noqa: F401  (fixture)
from tk_test_support import build_pdf, pdf_texts

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui.main_window_pdf_mark_sync import MainWindowPdfMarkSyncMixin
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition, utc_now_iso
from korrektor.core.domain.pdf_mark_fingerprint import pdf_fingerprints
from korrektor.infrastructure.pdf.mark_writeback import pdf_has_marker_stamps
from korrektor.infrastructure.pdf.own_rewrites import OwnRewrites


class _MarkWriter(MainWindowPdfMarkSyncMixin):
    """The real write path of the marks without a window."""

    def __init__(self, deps, exam) -> None:
        self.deps, self._current_exam = deps, exam
        self._pdf_documents = SimpleNamespace(invalidate=lambda _pdfs: None)

    def _build_correction_templates(self, exam):
        return {
            region.region_id: SimpleNamespace(page_number=region.page_number, box=tuple(region.box.to_dict().values())) for region in exam.regions
        }

    def write_all(self) -> None:
        wanted = pdf_fingerprints(self._current_exam)
        for pdf in self._pending_pdfs(wanted):
            self._write_pdf_marks(self._current_exam, pdf, wanted[pdf])


@pytest.fixture
def setup(tmp_path, dialogs):  # noqa: F811
    """Controller and a one-person exam: two pages, one Superseiten-Bereich, one mark."""
    folder = tmp_path / "exam"
    folder.mkdir()
    build_pdf(folder / "a.pdf", 2, "A")
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="own", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=2,
        students=[StudentExam(student_id="a", display_name="Anna", pdf_filename="a.pdf", pdf_page_count=2)],
        regions=[RegionAssignment("r-a", "", 1, RegionBox(0, 0, 400, 400), ["1A"], ["A"], is_read_complete=True)],
        tasks=[TaskDefinition(code="1A", name="1A", max_points=10.0)],
        pdf_annotations=[PdfAnnotation("m1", "a.pdf", 1, "text", "8", "#d62828", 50.0, 60.0, task_code="1A", region_id="r-a")],
    )
    deps = build_gui_dependencies(tmp_path / "base")
    controller = UiIntentController(app=_FakeApp(), deps=deps)
    exam_file = deps.exam_repository.save_exam(exam)
    return controller, exam_file, folder / "a.pdf", dialogs


def _load(controller, exam_file):
    return controller._deps.exam_repository.load_exam(exam_file)


def _write_marks(controller, exam_file) -> None:
    _MarkWriter(controller._deps, _load(controller, exam_file)).write_all()


def _swap_pages(session) -> None:
    session.move_page(1)


def test_undo_and_redo_work_although_the_marks_were_written_into_the_pdf(setup):
    controller, exam_file, pdf, seen = setup
    _write_marks(controller, exam_file)
    _apply(controller, _load(controller, exam_file), _swap_pages)
    for step, first in ((None, "A 2"), (controller.undo, "A 1"), (controller.redo, "A 2"), (controller.undo, "A 1"), (controller.redo, "A 2")):
        if step is not None:
            assert step(), seen["errors"]
        _write_marks(controller, exam_file)
        assert pdf_texts(pdf)[0] == first and pdf_has_marker_stamps(pdf)


def test_a_chain_with_auswertungsseite_can_be_undone_and_redone_completely(setup):
    controller, exam_file, pdf, seen = setup
    _apply(controller, _load(controller, exam_file), _swap_pages)
    _write_marks(controller, exam_file)
    scores = {"a": {"1A": 8.0}}
    added = controller.append_student_result_report_to_pdfs_immediate(
        exam=_load(controller, exam_file), student_ids=["a"], scores=scores, chart_type="Spinnennetz", chart_scope="Pro Aufgabe"
    )
    assert added is not None
    controller.remove_student_result_report_from_pdfs_immediate(exam=added, student_ids=["a"])
    _write_marks(controller, exam_file)
    _apply(controller, _load(controller, exam_file), _swap_pages)

    for _round in range(2):
        for pages, first in ((2, "A 2"), (3, "A 2"), (2, "A 2"), (2, "A 1")):
            assert controller.undo(), seen["errors"]
            assert (len(pdf_texts(pdf)), pdf_texts(pdf)[0]) == (pages, first)
            _write_marks(controller, exam_file)
        for pages, first in ((2, "A 2"), (3, "A 2"), (2, "A 2"), (2, "A 1")):
            assert controller.redo(), seen["errors"]
            assert (len(pdf_texts(pdf)), pdf_texts(pdf)[0]) == (pages, first)
    assert not seen["errors"]


def test_a_foreign_change_still_stops_the_undo_even_with_marks_written_afterwards(setup):
    controller, exam_file, pdf, seen = setup
    _apply(controller, _load(controller, exam_file), _swap_pages)
    build_pdf(pdf, 2, "fremd")
    _write_marks(controller, exam_file)
    assert not controller.undo()
    assert "außerhalb von Korrektor verändert" in seen["errors"][0]
    assert pdf_texts(pdf)[0].startswith("fremd 1")


def test_noting_both_directions_never_ends_in_a_circle(tmp_path):
    rewrites = OwnRewrites()
    first, second = tmp_path / "1", tmp_path / "2"
    first.write_bytes(b"1")
    second.write_bytes(b"2")
    one, two = rewrites.identity(first), rewrites.identity(second)
    rewrites.note(second, one)
    rewrites.note(first, two)
    assert rewrites.is_same(first, two) and rewrites.is_same(second, one)
