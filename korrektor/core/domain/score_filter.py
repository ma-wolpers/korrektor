"""Supersymbol filter: one value per person and the condition it must meet (pure, no GUI).

The value is either the points of a task (or a sum of tasks,
`compute_student_value`) or how often one expectation of the Abhakeliste is
ticked (`tick_count_values`: 0/1 for a box, n for a deduction counted per
mistake). Both go through the same comparison (`filter_matching_student_ids`),
so "abgehakt" is ``>= 1`` and "nicht abgehakt" is ``== 0`` there - no second
evaluation path. A person without a value (``None``) is never matched.

GRENZE: an expectation belongs to one code, so the filter by expectation
exists only for a single (sub)task, never for "Aufgabe N gesamt".
"""

from __future__ import annotations

from typing import Iterable, Literal, Mapping, Sequence

from korrektor.core.domain.task_spec import parent_task_codes, subtask_codes

FilterOperator = Literal["<", "<=", "==", ">=", ">"]

# Points are persisted with 2 decimal places (CsvScoreRepository.save_score:
# f"{points:.2f}") - this is the system's actual points precision, so "=="
# rounds both sides to it instead of using an arbitrary epsilon.
_POINTS_PRECISION = 2


def compute_student_value(points_by_task: dict[str, float], task_codes: Sequence[str]) -> float | None:
    """Resolve one student's filter value: a single task's points, or their sum.

    Returns `None` (never 0) if any of `task_codes` has no recorded points
    for this student - a missing component must exclude the student from
    the filter, not be silently treated as a zero score.
    """
    values: list[float] = []
    for task_code in task_codes:
        value = points_by_task.get(task_code)
        if value is None:
            return None
        values.append(value)
    return sum(values) if values else None


def tick_count_values(
    ticks: Mapping[str, Mapping[str, Sequence[int]]],
    student_ids: Iterable[str],
    code: str,
    index: int,
) -> dict[str, float | None]:
    """How often expectation ``index`` of ``code`` is ticked, per person (`ExamProject.expectation_ticks`).

    0 or 1 for a box, the number of mistakes for a counted deduction (the
    index is stored once per mistake). ``None`` - excluded from every filter,
    like missing points in `compute_student_value` - when the person has no
    tick list for ``code``: not scored yet, or scored by hand (typed points
    drop the ticks). An empty list is a deliberate "nothing ticked" and gives
    0, so it matches "nicht abgehakt".
    """
    values: dict[str, float | None] = {}
    for student_id in student_ids:
        listed = ticks.get(student_id, {}).get(code)
        values[student_id] = None if listed is None else float(list(listed).count(index))
    return values


def main_task_sums(region_codes: Sequence[str], exam_codes: Iterable[str]) -> list[tuple[str, list[str]]]:
    """``(main task, its subtasks)`` for every whole task the Supersymbol filter can sum up.

    For each of ``region_codes`` (the Bereich's tasks, in order) every main
    task above it (`parent_task_codes`, outermost first) is offered once,
    with **all** of its subtasks in the exam (``exam_codes``), not only those
    in this Bereich: ``2B`` -> ``("2", ["2A", "2B", "2C"])``. A main task with
    only one subtask is skipped - its sum would just repeat that subtask.
    """
    exam_codes = list(exam_codes)
    groups: list[tuple[str, list[str]]] = []
    offered: set[str] = set()
    for code in region_codes:
        for main in parent_task_codes(code):
            if main in offered:
                continue
            offered.add(main)
            members = subtask_codes(main, exam_codes)
            if len(members) > 1:
                groups.append((main, members))
    return groups


def matches_condition(value: float, operator: FilterOperator, target: float) -> bool:
    """Evaluate one comparison, at the system's actual points precision for "=="."""
    if operator == "==":
        return round(value, _POINTS_PRECISION) == round(target, _POINTS_PRECISION)
    if operator == "<":
        return value < target
    if operator == "<=":
        return value <= target
    if operator == ">=":
        return value >= target
    if operator == ">":
        return value > target
    raise ValueError(f"Unbekannter Operator: {operator}")


def filter_matching_student_ids(
    values_by_student: dict[str, float | None],
    operator: FilterOperator,
    target: float,
) -> list[str]:
    """Return the student_ids whose value satisfies the condition.

    Students with a `None` value (see `compute_student_value`) are always
    excluded, never coerced to 0. This is also the operation the UI must use
    to check "does this filter value have >= 1 match?" before proceeding -
    there is deliberately no separate "list all matchable values" API that
    would conflate value discovery with match-existence checking.
    """
    return [
        student_id
        for student_id, value in values_by_student.items()
        if value is not None and matches_condition(value, operator, target)
    ]
