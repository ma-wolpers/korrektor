"""Noten-CSV (aus Kartograph) lesen, Namen den Klausurpersonen zuordnen, gespeicherte Form."""

from __future__ import annotations

import pytest

from korrektor.core.domain.course_grade_import import (
    GradeRow,
    GradeTableError,
    assignment_problem,
    match_grade_rows,
    match_strength,
    name_words,
    parse_grade_table,
)
from korrektor.core.domain.course_grades import CourseGradeEntry, CourseGrades
from korrektor.core.domain.models import ExamProject


def test_reads_kartograph_semicolon_file_with_header_as_title():
    table = parse_grade_table("Name;Trendnote\r\nAnna M;2-\r\nBen;\r\n")
    assert table.value_title == "Trendnote"
    assert table.rows == (GradeRow("Anna M", "2-"), GradeRow("Ben", ""))


@pytest.mark.parametrize("text", ["Name,Note\nAnna,\"2,3\"\n", "Name\tNote\nAnna\t2,3\n"])
def test_comma_and_tab_files_are_detected(text):
    assert parse_grade_table(text).rows == (GradeRow("Anna", "2,3"),)


def test_multiline_values_and_extra_columns_survive():
    table = parse_grade_table('Name;Notiz;Extra\nAnna;"erste\nzweite";x\n')
    assert table.rows == (GradeRow("Anna", "erste\nzweite"),)


@pytest.mark.parametrize(
    ("text", "message"),
    [("Name\nAnna\n", "zwei Spalten"), ("Name;Note\n", "keine Namen"), ("Name;Note\nAnna;1\nAnna;2\n", "mehrfach")],
)
def test_unusable_files_are_explained(text, message):
    with pytest.raises(GradeTableError, match=message):
        parse_grade_table(text)


def test_name_words_normalize_and_flip_last_first():
    assert name_words("Anna-Lena Müller") == ("anna", "lena", "mueller")
    assert name_words("Núñez, José") == ("jose", "nunez")


@pytest.mark.parametrize(
    ("csv_name", "exam_name", "strength"),
    [("Anna", "Anna Müller", 2), ("Anna M", "Anna Müller", 3), ("Anna Mü", "Anna Mueller", 3),
     ("Anna Lena", "Anna Lena Schmidt", 4), ("Anna S", "Anna Müller", 0), ("Jan", "Jana Berg", 0),
     ("Anna", "Müller, Anna", 2), ("Anna M", "Anna", 0)],
)
def test_match_strength(csv_name, exam_name, strength):
    assert match_strength(csv_name, exam_name) == strength


def test_namesakes_are_told_apart_by_surname_letters():
    rows = [GradeRow("Anna M", "2"), GradeRow("Anna S", "3"), GradeRow("Ben", "1")]
    exam = {"s1": "Anna Schulz", "s2": "Anna Müller", "s3": "Ben Kaya"}
    assert match_grade_rows(rows, exam) == {"s1": "Anna S", "s2": "Anna M", "s3": "Ben"}


def test_the_more_precise_name_wins():
    rows = [GradeRow("Anna", "2"), GradeRow("Anna Lena", "3")]
    assert match_grade_rows(rows, {"a": "Anna Lena Schmidt", "b": "Anna Berg"}) == {"a": "Anna Lena", "b": "Anna"}


def test_nothing_is_guessed_when_two_people_want_the_same_name():
    rows = [GradeRow("Tom", "2")]
    assert match_grade_rows(rows, {"a": "Tom Maier", "b": "Tom Mayer", "c": "Lea"}) == {"a": None, "b": None, "c": None}


def test_assignment_problem_names_double_use():
    problem = assignment_problem({"a": "Tom", "b": "Tom", "c": None}, {"a": "Tom Maier", "b": "Tom Mayer"})
    assert "„Tom“: Tom Maier, Tom Mayer" in problem
    assert assignment_problem({"a": "Tom", "b": None}, {}) is None


def test_course_grades_drop_empty_values_and_need_a_label():
    grades = CourseGrades.normalized(" Trendnote ", {"a": " 2- ", "b": "", " ": "1"})
    assert grades == CourseGrades("Trendnote", {"a": "2-"})
    assert grades.entry_for("a") == CourseGradeEntry("Trendnote", "2-") and grades.entry_for("b") is None
    assert CourseGrades.normalized("", {"a": "1"}) is None and CourseGrades.normalized("Note", {"a": ""}) is None


def test_course_grades_round_trip_and_tolerate_foreign_data():
    grades = CourseGrades("Endnote", {"a": "1"})
    assert CourseGrades.from_dict(grades.to_dict()) == grades
    assert CourseGrades.from_dict(None) is None and CourseGrades.from_dict({"label": "x"}) is None


def test_exam_keeps_course_grades_and_older_exams_have_none():
    exam = ExamProject(exam_id="e", exam_name="K1", folder_path="x", created_at="t", updated_at="t", standard_page_count=1)
    assert ExamProject.from_dict(exam.to_dict()).course_grades is None
    exam.course_grades = CourseGrades("Trendnote", {"s1": "2"})
    assert ExamProject.from_dict(exam.to_dict()).course_grades == CourseGrades("Trendnote", {"s1": "2"})
    raw = exam.to_dict()
    del raw["course_grades"]
    assert ExamProject.from_dict(raw).course_grades is None
