import pytest

from korrektor.core.domain.score_filter import (
    compute_student_value,
    filter_matching_student_ids,
    main_task_sums,
    matches_condition,
    tick_count_values,
)

_TICKS = {
    "anna": {"1A": [0, 2, 3, 3]},  # 0 and 2 ticked, deduction 3 counted twice
    "ben": {"1A": [2]},
    "cem": {"1A": []},  # deliberately nothing ticked
    "dila": {"1B": [0]},  # no list for 1A: not scored by the Abhakeliste
}
_STUDENTS = ["anna", "ben", "cem", "dila", "emil"]


def test_tick_count_values_counts_the_index_and_leaves_people_without_a_list_out() -> None:
    assert tick_count_values(_TICKS, _STUDENTS, "1A", 0) == {"anna": 1.0, "ben": 0.0, "cem": 0.0, "dila": None, "emil": None}
    assert tick_count_values(_TICKS, _STUDENTS, "1A", 3)["anna"] == 2.0


def test_tick_count_values_through_the_one_filter() -> None:
    ticked = filter_matching_student_ids(tick_count_values(_TICKS, _STUDENTS, "1A", 0), ">=", 1)
    not_ticked = filter_matching_student_ids(tick_count_values(_TICKS, _STUDENTS, "1A", 0), "==", 0)
    assert ticked == ["anna"]
    assert not_ticked == ["ben", "cem"]  # empty list counts, missing list (hand points/unscored) never
    assert filter_matching_student_ids(tick_count_values(_TICKS, _STUDENTS, "1A", 3), ">", 1) == ["anna"]


def test_compute_student_value_single_task() -> None:
    assert compute_student_value({"1a": 3.0, "1b": 2.0}, ["1a"]) == 3.0


def test_compute_student_value_sums_multiple_tasks() -> None:
    assert compute_student_value({"1a": 3.0, "1b": 2.0}, ["1a", "1b"]) == 5.0


def test_compute_student_value_returns_none_when_a_task_is_missing() -> None:
    # Sum semantics: one missing component excludes the student entirely,
    # rather than silently summing only the tasks that are present.
    assert compute_student_value({"1a": 3.0}, ["1a", "1b"]) is None


def test_compute_student_value_returns_none_for_missing_single_task() -> None:
    assert compute_student_value({}, ["1a"]) is None


@pytest.mark.parametrize(
    "operator, value, target, expected",
    [
        ("<", 2.0, 3.0, True),
        ("<", 3.0, 3.0, False),
        ("<=", 3.0, 3.0, True),
        (">=", 3.0, 3.0, True),
        (">", 3.0, 2.0, True),
        (">", 2.0, 3.0, False),
        ("==", 3.0, 3.0, True),
        ("==", 3.0, 3.1, False),
    ],
)
def test_matches_condition(operator, value, target, expected) -> None:
    assert matches_condition(value, operator, target) is expected


def test_matches_condition_equality_uses_points_precision_not_float_epsilon() -> None:
    # 0.1 + 0.2 != 0.3 in raw float - must still match at 2-decimal precision,
    # the precision points are actually persisted at (CsvScoreRepository).
    assert matches_condition(0.1 + 0.2, "==", 0.3) is True


def test_matches_condition_rejects_unknown_operator() -> None:
    with pytest.raises(ValueError):
        matches_condition(1.0, "!=", 1.0)  # type: ignore[arg-type]


def test_filter_matching_student_ids_excludes_none_values() -> None:
    values = {"alice": 5.0, "bob": None, "carla": 2.0}
    assert filter_matching_student_ids(values, "<", 4.0) == ["carla"]


def test_filter_matching_student_ids_returns_empty_list_for_no_matches() -> None:
    values = {"alice": 5.0, "bob": 6.0}
    assert filter_matching_student_ids(values, "<", 1.0) == []


def test_main_task_sums_cover_all_subtasks_of_the_exam_not_only_the_bereich() -> None:
    exam_codes = ["1A", "2A", "2B", "2C", "3", "4.1A", "4.1B", "4.2"]
    assert main_task_sums(["2B"], exam_codes) == [("2", ["2A", "2B", "2C"])]
    assert main_task_sums(["2A", "2B", "4.1A"], exam_codes) == [
        ("2", ["2A", "2B", "2C"]),
        ("4", ["4.1A", "4.1B", "4.2"]),
        ("4.1", ["4.1A", "4.1B"]),
    ]


def test_main_task_sums_skip_tasks_without_or_with_a_single_subtask() -> None:
    assert main_task_sums(["1A", "3"], ["1A", "2A", "2B", "3"]) == []
