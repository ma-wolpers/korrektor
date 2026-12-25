"""The whole way of an incomplete scan, without windows: Auto-Justierung -> apply -> regions -> points -> grade -> PDF -> Nachscan -> undo.

Synthetic exam of four pages with one task of 10 points each. Anna is
complete, Ben lacks pages 2 and 4 and brings page 2 later (Nachscan).
"""

from __future__ import annotations

from pathlib import Path

import fitz
import pytest
from test_scan_auto_adjust_gaps import _run, _scan
from test_scan_workshop_apply import _apply, _FakeApp, dialogs  # noqa: F401  (fixture)

from korrektor.adapters.bootstrap.wiring import build_gui_dependencies
from korrektor.adapters.gui.main_window_correction_segments import MainWindowCorrectionSegmentsMixin
from korrektor.adapters.gui.ui_intent_controller import UiIntentController
from korrektor.core.domain.exam_evaluation import REASON_PAGES_OPEN
from korrektor.core.domain.exam_import_plan import ExamImportPlan, PageAppend
from korrektor.core.domain.grading_scale import SCALE_TYPE_SCHOOL_1_6, GradeThreshold, GradingScaleSnapshot
from korrektor.core.domain.models import ExamProject, StudentExam, utc_now_iso
from korrektor.infrastructure.pdf.mark_stamps import MARKER_SUBJECT_PREFIX
from korrektor.infrastructure.pdf.mark_writeback import write_marks_into_pdf
from tests.scan_fixtures import image_pdf, template_pdf

_SCANS = {"a.pdf": [1, 2, 3, 4], "b.pdf": [3, 1]}  # Ben's two pages are also in the wrong order


@pytest.fixture
def half_exam(tmp_path):
    """``(controller, repository, exam, exam file, template)`` with the raw scans as a new exam."""
    folder = tmp_path / "exam"
    folder.mkdir()
    template = template_pdf(tmp_path / "vorlage.pdf", pages=4)
    with fitz.open(template) as document:
        for person, (pdf, pages) in enumerate(_SCANS.items()):
            image_pdf(folder / pdf, [_scan(document, page, person * 10 + page) for page in pages])
        image_pdf(tmp_path / "nachscan.pdf", [_scan(document, 2, 12)])
    now = utc_now_iso()
    exam = ExamProject(
        exam_id="half", exam_name="Mathe", folder_path=str(folder), created_at=now, updated_at=now, standard_page_count=2,
        students=[StudentExam("a", "Anna", "a.pdf", 4), StudentExam("b", "Ben", "b.pdf", 2)],
        grading_scale_snapshot=GradingScaleSnapshot(
            "s", "Mathe", "Mathe", "8", "Schule", SCALE_TYPE_SCHOOL_1_6,
            thresholds=[GradeThreshold(80.0, "2"), GradeThreshold(0.0, "5")], assigned_at="t",
        ),
    )
    deps = build_gui_dependencies(tmp_path / "base")
    controller = UiIntentController(app=_FakeApp(), deps=deps)
    exam_file = deps.exam_repository.save_exam(exam)
    return controller, deps.exam_repository, deps.exam_repository.load_exam(exam_file), exam_file, template


def _auto_adjust(controller, exam, template):
    """Run the Auto-Justierung over the exam's PDFs and apply its suggestion."""
    folder = Path(exam.folder_path)
    result = _run({student.pdf_filename: folder / student.pdf_filename for student in exam.students}, template)
    return _apply(controller, exam, lambda session: session.apply_auto_plan(result.plans, result.slot_count))


def _stamped_pages(path) -> list[int]:
    """1-based PDF pages carrying a Korrektor stamp."""
    with fitz.open(path) as document:
        return [
            page.number + 1 for page in document
            if any(str((annot.info or {}).get("subject", "")).startswith(MARKER_SUBJECT_PREFIX) for annot in page.annots() or [])
        ]


def test_from_a_half_scan_to_the_grade_and_back(half_exam, tmp_path, dialogs):  # noqa: F811
    controller, repository, exam, exam_file, template = half_exam
    folder = tmp_path / "exam"

    exam = _auto_adjust(controller, exam, template)
    ben = exam.students[1]
    assert (ben.missing_pages, ben.pdf_page_count, ben.pages()) == ((2, 4), 2, [1, 3])
    assert exam.students[0].missing_pages == () and exam.standard_page_count == 4

    for page in range(1, 5):  # a Superseiten-Bereich on every page, also where Ben's is missing
        exam = controller.upsert_region_immediate(
            exam=exam, student_pdf="", page_number=page, box=(50, 80, 500, 400), task_specs=[(str(page), 10.0)]
        )
    assert dialogs["errors"] == [] and [region.page_number for region in exam.regions] == [1, 2, 3, 4]

    scores = {"a": {"1": 9.0, "2": 9.0, "3": 9.0, "4": 9.0}, "b": {"1": 8.0, "3": 8.0}}
    data = controller.compute_exam_evaluation_for_exam(exam=exam, scores=scores)
    assert [(r.total_achieved_points, r.total_max_points, r.grade_label) for r in data.results] == [(36.0, 40.0, "2"), (16.0, 20.0, "2")]

    region = exam.regions[2]
    exam = controller.apply_super_symbol_immediate(
        exam=exam, region_id=region.region_id, page_number=3, matched_student_ids=["a", "b"],
        annotation_type="symbol", content="✓", color_hex="#ff0000", font_size=14.0, x=200.0, y=200.0,
    )
    copy = tmp_path / "ben_mit_symbol.pdf"
    copy.write_bytes((folder / "b.pdf").read_bytes())
    own_marks = [mark for mark in exam.pdf_annotations if mark.student_pdf == "b.pdf"]
    assert write_marks_into_pdf(copy, ben, own_marks, MainWindowCorrectionSegmentsMixin._build_correction_templates(exam)) == []
    assert _stamped_pages(copy) == [2]  # place 3 is the second page of Ben's PDF

    with fitz.open(tmp_path / "nachscan.pdf") as document:
        exam = controller.import_split_into_exam_immediate(
            exam=exam, document=document, plan=ExamImportPlan((), (PageAppend(exam.students[1], ((1, 1),)),), ())
        )
    waiting = controller.compute_exam_evaluation_for_exam(exam=exam, scores=scores)
    assert waiting.grade_reasons == {"b": REASON_PAGES_OPEN}  # the new page is not assigned to anything yet

    exam = _auto_adjust(controller, exam, template)
    ben = exam.students[1]
    assert (ben.missing_pages, ben.pdf_page_count) == ((4,), 3)
    assert [mark.page_number for mark in exam.pdf_annotations if mark.student_pdf == "b.pdf"] == [3] and ben.pdf_page(3) == 3
    scores["b"]["2"] = 2.0
    result = controller.compute_exam_evaluation_for_exam(exam=exam, scores=scores).results[1]
    assert (result.total_achieved_points, result.total_max_points, result.grade_label) == (18.0, 30.0, "5")

    controller.undo()
    controller.undo()
    before = repository.load_exam(exam_file).students[1]
    assert (before.missing_pages, before.pdf_page_count) == ((2, 4), 2)
    controller.redo()
    controller.redo()
    after = repository.load_exam(exam_file).students[1]
    assert (after.missing_pages, after.pdf_page_count) == ((4,), 3)
    assert dialogs["errors"] == []
