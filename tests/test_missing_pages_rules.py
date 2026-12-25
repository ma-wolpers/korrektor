"""Zuschnitt rules with known missing pages: where Superseiten-Bereiche may lie and which pages are open (pure)."""

from __future__ import annotations

from korrektor.core.domain.models import ExamProject, PersonTaskCompletion, RegionAssignment, RegionBox, StudentExam, TaskDefinition
from korrektor.core.domain.page_coverage import compute_uncovered_pages, open_pages, plan_page_for_all, uncovered_for_all
from korrektor.core.domain.progress import ProgressCalculator
from korrektor.core.domain.region_edit import region_placement_error
from korrektor.core.domain.submission_roster import standard_page_count_for
from korrektor.core.domain.task_regions import absent_tasks, missing_task_pages, shared_page_limit, superseiten_page_violations


def _exam(anna: tuple[int, ...], ben: tuple[int, ...]) -> ExamProject:
    """Anna and Ben with two real pages each and the given gaps; Bereich A on page 1."""
    return ExamProject(
        exam_id="x", exam_name="Mathe", folder_path="unused", created_at="t", updated_at="t", standard_page_count=2,
        students=[
            StudentExam("a", "Anna", "a.pdf", 2, missing_pages=anna),
            StudentExam("b", "Ben", "b.pdf", 2, missing_pages=ben),
        ],
        regions=[RegionAssignment("r", "", 1, RegionBox(0, 0, 10, 10), ["1"], ["A"])],
        tasks=[TaskDefinition("1", "1", 1.0)],
    )


def test_a_page_missing_in_one_scan_still_takes_a_superseiten_bereich():
    exam = _exam((3,), (1,))  # Anna 1, 2 - Ben 2, 3
    assert shared_page_limit(exam) == standard_page_count_for(exam.students) == 3
    assert [region_placement_error(exam, "", page) for page in (1, 2, 3)] == [None, None, None]
    assert superseiten_page_violations(exam) == []


def test_a_page_beyond_somebodys_pdf_or_missing_in_every_scan_does_not():
    exam = _exam((), (3,))
    assert "Fehlende Seite" in region_placement_error(exam, "", 3)
    exam.regions[0].page_number = 3
    assert superseiten_page_violations(exam) == ["Bereich A liegt auf Seite 3, die Anna nicht hat"]

    everybody = _exam((2,), (2,))
    assert "in allen Scans fehlt" in region_placement_error(everybody, "", 2)


def test_an_einzelseiten_bereich_needs_the_real_page():
    exam = _exam((1,), ())
    assert "keine Seite 1" in region_placement_error(exam, "a.pdf", 1)
    assert region_placement_error(exam, "a.pdf", 3) is None


def test_missing_pages_are_never_open():
    exam = _exam((2,), (1,))  # Anna 1, 3 - Ben 2, 3
    assert compute_uncovered_pages(exam) == {"a.pdf": [3], "b.pdf": [2, 3]}
    assert open_pages(exam) == [("a.pdf", 3), ("b.pdf", 2), ("b.pdf", 3)]
    assert uncovered_for_all(exam) == [2, 3]
    assert plan_page_for_all(exam, 2).affected == ("b.pdf",)


def test_a_task_is_absent_without_a_page_of_the_person_unless_points_are_recorded():
    exam = _exam((), (1,))  # Bereich A with task 1 on page 1; Ben lacks page 1
    exam.regions.append(RegionAssignment("s", "a.pdf", 2, RegionBox(0, 0, 10, 10), ["2"], ["B"]))
    exam.regions.append(RegionAssignment("t", "", 2, RegionBox(0, 0, 10, 10), ["3"], ["C"]))
    exam.tasks += [TaskDefinition("2", "2", 1.0), TaskDefinition("3", "3", 1.0), TaskDefinition("4", "4", 1.0)]
    anna, ben = exam.students
    assert absent_tasks(exam, anna, {}) == []
    assert absent_tasks(exam, ben, {}) == ["1", "2"]  # 2 is only on Anna's Einzelseite; 4 has no Bereich yet, for nobody
    assert absent_tasks(exam, ben, {"1": 0.0}) == ["2"]
    assert missing_task_pages(exam, "1", ben) == [1] and missing_task_pages(exam, "2", ben) == []


def test_progress_waits_only_for_persons_who_have_the_task():
    exam = _exam((), (1,))
    exam.person_task_completions.append(PersonTaskCompletion("a", "1", True))
    assert ProgressCalculator().compute(exam).corrected_task_count == 1
    exam.students[1].missing_pages = ()
    assert ProgressCalculator().compute(exam).corrected_task_count == 0
