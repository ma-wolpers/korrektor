"""Pages added by a Nachscan: where they are noted, how the note follows the page, and which pages count as new."""

import pytest

from korrektor.core.domain.exam_import_plan import apply_exam_import, plan_exam_import
from korrektor.core.domain.models import ExamProject, PdfAnnotation, StudentExam
from korrektor.core.domain.page_geometry import PageTransform
from korrektor.core.domain.page_origin import marked_places, new_places
from korrektor.core.domain.page_remap import PdfPagePlan, remap_exam
from korrektor.core.domain.pdf_split_naming import SplitSection, plan_split_files
from korrektor.core.domain.restore_state import restored_exam
from korrektor.core.domain.schema_migration import migrate_schema
from korrektor.core.domain.submission_roster import add_submissions, adopt_page_counts, build_student
from korrektor.core.domain.validation import ExamStructureError, validate_regions


def _exam(*students: StudentExam, marks: tuple[tuple[str, int], ...] = ()) -> ExamProject:
    """An exam with a correction mark on each ``(pdf, place)`` of ``marks``."""
    annotations = [PdfAnnotation(f"m{index}", pdf, place, "symbol", "✓", "#ff0000", 10.0, 10.0, page_level=True) for index, (pdf, place) in enumerate(marks)]
    return ExamProject("e", "Mathe", "x", "", "", 1, students=list(students), pdf_annotations=annotations)


def _anna(pages: int = 2, **extra) -> StudentExam:
    return StudentExam("anna", "Anna", "Anna.pdf", pages, **extra)


def test_a_nachscan_is_noted_behind_the_gaps_and_a_new_person_is_all_new():
    exam = _exam(_anna(missing_pages=(2,)), StudentExam("cem", "Cem", "Cem.pdf", 3))
    plan = plan_exam_import(exam, plan_split_files([SplitSection(1, 3, "Anna"), SplitSection(4, 5, "Ben")]).files)
    apply_exam_import(exam, plan, {"Anna.pdf": 5})
    anna, cem, ben = exam.students
    assert (anna.added_pages, cem.added_pages, ben.added_pages) == ((4, 5, 6), (), (1, 2))
    validate_regions(exam)
    assert [student.added_pages for student in ExamProject.from_dict(exam.to_dict()).students] == [(4, 5, 6), (), (1, 2)]


def test_the_next_nachscan_replaces_the_note_and_corrected_pages_count_as_old():
    exam = _exam(_anna(4, added_pages=(3, 4)), marks=(("Anna.pdf", 3), ("Ben.pdf", 4)))
    assert marked_places(exam, exam.students[0]) == {3} and new_places(exam, exam.students[0]) == {4}
    adopt_page_counts(exam, {"anna": 6})
    assert exam.students[0].added_pages == (5, 6)
    adopt_page_counts(exam, {"anna": 6})
    assert exam.students[0].added_pages == (5, 6)
    adopt_page_counts(exam, {"anna": 5})
    assert (exam.students[0].added_pages, exam.students[0].missing_pages) == ((5,), (6,))
    validate_regions(exam)


def test_submissions_from_the_folder_are_new_but_a_new_exam_has_no_new_pages():
    exam = _exam()
    student = build_student("Dora.pdf", 2)
    assert student.added_pages == ()
    add_submissions(exam, [student])
    assert exam.students[0].added_pages == (1, 2) and exam.standard_page_count == 2


def test_the_note_follows_its_page_through_the_scan_werkstatt():
    exam = _exam(_anna(5, added_pages=(3, 4, 5)))
    transforms = {page: PageTransform(595.0, 842.0, 0.0) for page in range(1, 6)}
    plan = PdfPagePlan({1: 1, 2: 4, 3: 2, 4: None, 5: 5}, transforms, new_page_count=5, added_places=frozenset({3}))
    after = remap_exam(exam, {"Anna.pdf": plan}).exam.students[0]
    assert after.added_pages == (2, 5)  # page 4 is deleted, place 3 comes from a backup


def test_restoring_an_earlier_state_brings_its_note_back():
    then, now = _exam(_anna(4, added_pages=(3, 4))), _exam(_anna(3, added_pages=(2,)))
    assert restored_exam(then, now).students[0].added_pages == (3, 4)


def test_older_files_have_no_added_pages_and_broken_ones_are_refused():
    raw = _exam(_anna()).to_dict()
    raw["schema_version"] = 8
    del raw["students"][0]["added_pages"]
    assert ExamProject.from_dict(migrate_schema(raw)).students[0].added_pages == ()
    for broken in ((3,), (1, 1), (0,)):
        with pytest.raises(ExamStructureError, match="Nachscan bei Anna"):
            validate_regions(_exam(_anna(added_pages=broken)))
