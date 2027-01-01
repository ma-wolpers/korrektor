"""Pages added by a Nachscan: where they are noted, how the note follows the page, and which pages count as new."""

import pytest

from korrektor.core.domain.exam_import_plan import apply_exam_import, plan_exam_import
from korrektor.core.domain.models import ExamProject, PdfAnnotation, PersonTaskCompletion, RegionAssignment, RegionBox, StudentExam, TaskDefinition
from korrektor.core.domain.page_geometry import PageTransform
from korrektor.core.domain.page_origin import marked_places, new_places, new_task_regions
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


def _tasks_exam(added: tuple[int, ...] = (2, 3)) -> ExamProject:
    """Anna with pages 1-3: 1A and 1B on page 2, 2A on pages 1 and 3, 3A on page 1; Ben has the same pages from the start."""
    box = RegionBox(0.0, 0.0, 100.0, 100.0)
    places = (("p1", 1, ["2A", "3A"]), ("p2", 2, ["1A", "1B"]), ("p3", 3, ["2A"]))
    exam = _exam(_anna(3, added_pages=added), StudentExam("ben", "Ben", "Ben.pdf", 3))
    exam.regions = [RegionAssignment(region_id, "", page, box, codes, [region_id]) for region_id, page, codes in places]
    exam.tasks = [TaskDefinition(code, code, 2.0) for code in ("1A", "1B", "2A", "3A")]
    return exam


def _mark(code: str, place: int, pdf: str = "Anna.pdf") -> PdfAnnotation:
    return PdfAnnotation(f"m-{code}-{place}", pdf, place, "symbol", "✓", "#ff0000", 10.0, 10.0, task_code=code)


def _still_new(exam: ExamProject, scores=None) -> dict[str, set[str]]:
    """``{task code: region ids}`` that are new for Anna; nobody else may ever appear."""
    found = new_task_regions(exam, scores or {})
    assert {student for student, _code in found} <= {"anna"}
    return {code: set(regions) for (_student, code), regions in found.items()}


def test_every_task_on_a_later_page_is_new_until_it_is_evaluated():
    everything = {"1A": {"p2"}, "1B": {"p2"}, "2A": {"p3"}}
    exam = _tasks_exam()
    assert _still_new(exam) == everything and _still_new(_tasks_exam(added=())) == {}
    without_1a = {"1B": {"p2"}, "2A": {"p3"}}
    exam.pdf_annotations = [_mark("1A", 2)]
    assert _still_new(exam) == without_1a  # 1B on the same page is still to be looked at
    exam.pdf_annotations = [_mark("1A", 2, "Ben.pdf"), _mark("", 2)]
    assert _still_new(exam) == everything  # another person, or a mark of no task
    exam.pdf_annotations = []
    assert _still_new(exam, {"anna": {"1a": 0.0}, "ben": {"1B": 2.0}}) == without_1a  # 0 points are points
    exam.expectation_ticks = {"anna": {"1A": []}}
    assert _still_new(exam) == without_1a  # no tick at all means 0 points on purpose
    exam.expectation_ticks = {}
    exam.person_task_completions = [PersonTaskCompletion("anna", "1A"), PersonTaskCompletion("anna", "1B", is_finished=False)]
    assert _still_new(exam) == without_1a


def test_points_from_the_old_part_of_a_task_say_nothing_about_its_new_page():
    """2A lies on old page 1 and new page 3: points and "Fertig" may be from before the Nachscan."""
    exam = _tasks_exam()
    exam.person_task_completions = [PersonTaskCompletion("anna", "2A")]
    exam.pdf_annotations = [_mark("2A", 1)]
    assert _still_new(exam, {"anna": {"2A": 1.0}})["2A"] == {"p3"}
    exam.pdf_annotations.append(_mark("2A", 3))
    assert "2A" not in _still_new(exam, {"anna": {"2A": 1.0}})
