"""Auswertung with missing pages: only what is there counts, for the points and for the maximum (pure)."""

from __future__ import annotations

from dataclasses import replace

import pytest

from korrektor.core.domain.exam_evaluation import (
    REASON_ALL_ABSENT,
    REASON_INCOMPLETE,
    REASON_PAGES_OPEN,
    compute_exam_evaluation,
    grade_reason,
    task_rows,
)
from korrektor.core.domain.grading_scale import SCALE_TYPE_SCHOOL_1_6, GradeThreshold, GradingScaleSnapshot
from korrektor.core.domain.live_text import current_live_texts, live_text
from korrektor.core.domain.model_students import LIVE_GRADE, LIVE_PERCENT, LIVE_POINTS, LiveValue
from korrektor.core.domain.models import (
    ExamProject,
    PdfAnnotation,
    PersonTaskCompletion,
    RegionAssignment,
    RegionBox,
    StudentExam,
    TaskCategory,
    TaskDefinition,
)
from korrektor.core.domain.report_sections import absence_note
from korrektor.core.domain.student_absence import student_absence
from korrektor.core.domain.student_result import StudentResult, category_competency_percentages, compute_student_result
from korrektor.core.domain.submission_roster import uneven_page_counts

_SCALE = GradingScaleSnapshot(
    "s", "Mathe", "Mathe", "8", "Schule", SCALE_TYPE_SCHOOL_1_6,
    thresholds=[GradeThreshold(80.0, "2"), GradeThreshold(50.0, "4"), GradeThreshold(0.0, "6")], assigned_at="t",
)


def _exam(*missing_ben: int) -> ExamProject:
    """40 points: 1 (10) on page 1, 2 (20) on page 2, 3 (10) on page 3; Anna has all, Ben lacks ``missing_ben``."""
    points = {"1": 10.0, "2": 20.0, "3": 10.0}
    return ExamProject(
        exam_id="x", exam_name="Mathe", folder_path="unused", created_at="t", updated_at="t", standard_page_count=3,
        students=[
            StudentExam("a", "Anna", "a.pdf", 3),
            StudentExam("b", "Ben", "b.pdf", 3 - len(missing_ben), missing_pages=missing_ben),
        ],
        regions=[RegionAssignment(f"r{page}", "", page, RegionBox(0, 0, 10, 10), [str(page)], [f"R{page}"]) for page in (1, 2, 3)],
        tasks=[TaskDefinition(code, code, value) for code, value in points.items()],
    )


def _result(exam: ExamProject, index: int, scores: dict[str, float]) -> StudentResult:
    student = exam.students[index]
    return compute_student_result(
        student_id=student.student_id, display_name=student.display_name, scores_by_task=scores, all_tasks=exam.tasks,
        categories=[TaskCategory("early", "Vorn"), TaskCategory("late", "Hinten")],
        category_assignments={"1": "early", "2": "early", "3": "late"},
        grading_scale_snapshot=_SCALE, course_grade=None, class_notes={}, absence=student_absence(exam, student, scores),
    )


def test_24_of_30_are_80_percent_when_the_page_with_the_other_ten_points_is_missing():
    result = _result(_exam(3), 1, {"1": 6.0, "2": 18.0})
    assert (result.total_achieved_points, result.total_max_points) == (24.0, 30.0)
    assert (result.grade_percentage, result.grade_label) == (80.0, "2")
    assert result.absent_codes == ["3"] and result.pages_missing
    late = result.category_results[1]
    assert late.is_absent and late.achieved_points is None and late.max_points == 0
    assert category_competency_percentages(result) == [("Vorn", 80.0)]


def test_an_unscored_task_that_is_there_still_blocks_the_grade():
    result = _result(_exam(3), 1, {"1": 6.0})
    assert result.grade_label is None and grade_reason(result, _SCALE) == REASON_INCOMPLETE


def test_points_entered_for_a_missing_page_count_with_their_maximum():
    result = _result(_exam(3), 1, {"1": 6.0, "2": 18.0, "3": 0.0})
    assert (result.total_achieved_points, result.total_max_points, result.absent_codes) == (24.0, 40.0, [])


def test_no_grade_while_a_page_is_still_unassigned():
    """Ben's page 4 may be the forgotten task 3: without the check the grade would silently be too good."""
    exam = _exam(3)
    exam.students[1] = replace(exam.students[1], pdf_page_count=3)
    scores = {"1": 6.0, "2": 18.0}
    result = _result(exam, 1, scores)
    assert result.grade_label is None and grade_reason(result, _SCALE) == REASON_PAGES_OPEN
    assert _result(exam, 0, {**scores, "3": 5.0}).grade_label is not None  # Anna misses nothing
    problem = live_text(
        LiveValue(LIVE_GRADE), tasks=exam.tasks, scores_by_task=scores, grading_scale_snapshot=_SCALE,
        absence=student_absence(exam, exam.students[1], scores),
    )
    assert problem.text is None and "noch keiner Aufgabe zugeordnet" in problem.problem


def test_a_person_without_any_task_has_an_own_reason():
    exam = _exam(1, 2, 3)
    exam.students[1] = replace(exam.students[1], pdf_page_count=0)
    result = _result(exam, 1, {})
    assert result.all_absent and result.total_achieved_points is None
    assert grade_reason(result, _SCALE) == REASON_ALL_ABSENT


def test_class_statistics_count_only_persons_who_have_the_task():
    exam = _exam(3)
    results = [_result(exam, 0, {"1": 10.0, "2": 10.0, "3": 4.0}), _result(exam, 1, {"1": 6.0, "2": 18.0})]
    completions = [PersonTaskCompletion("a", "3", True), PersonTaskCompletion("b", "3", True)]  # Ben's flag is older than the gap
    data = compute_exam_evaluation(results, exam.tasks, completions, _SCALE)
    third = data.task_statistics[2]
    assert (third.scored_count, third.total_count, third.finished_count, third.average) == (1, 1, 1, 4.0)
    assert data.task_statistics[0].total_count == 2
    assert [row.is_absent for row in task_rows(results, set(), "3")] == [False, True]


@pytest.mark.parametrize("value, text", [
    (LiveValue(LIVE_POINTS, show_max=True), "24/30"),
    (LiveValue(LIVE_PERCENT), "80 %"),
    (LiveValue(LIVE_GRADE), "2"),
    (LiveValue(LIVE_POINTS, task_codes=("2", "3"), show_max=True), "18/20"),
    (LiveValue(LIVE_POINTS, task_codes=("3",)), "–"),
])
def test_inserted_values_follow_the_same_rule(value, text):
    exam = _exam(3)
    exam.grading_scale_snapshot = _SCALE
    exam.pdf_annotations = [PdfAnnotation("m", "b.pdf", 1, "text", "", "#000000", 1.0, 1.0, live_value=value)]
    assert current_live_texts(exam, {"b": {"1": 6.0, "2": 18.0}})["m"].text == text


def test_absence_note_and_uneven_page_hint():
    assert absence_note(["2A", "2B"], True) == "Ohne Aufgabe 2A, 2B (Seite fehlt im Scan)"
    assert absence_note(["2A"], False) == "Ohne Aufgabe 2A" and absence_note([], True) == ""
    exam = _exam()
    assert not uneven_page_counts(exam.students)
    exam.students[1] = replace(exam.students[1], pdf_page_count=2)
    assert uneven_page_counts(exam.students) and not uneven_page_counts(_exam(3).students)
