"""Sammel-PDF into an existing exam: Nachscan or new submission, and everything that is refused before writing."""

import pytest

from korrektor.core.domain.exam_import_plan import apply_exam_import, find_students, plan_exam_import
from korrektor.core.domain.models import ExamProject, StudentExam
from korrektor.core.domain.pdf_split_naming import SplitSection, plan_split_files


def _student(student_id, name, pdf, pages=3, **extra):
    return StudentExam(student_id=student_id, display_name=name, pdf_filename=pdf, pdf_page_count=pages, **extra)


def _exam(*students):
    return ExamProject(exam_id="e", exam_name="Mathe", folder_path="x", created_at="", updated_at="", standard_page_count=3, students=list(students))


def _plan(exam, *names):
    """One scan page per name, planned like the wizard does."""
    return plan_exam_import(exam, plan_split_files([SplitSection(i, i, name) for i, name in enumerate(names, start=1)]).files)


ANNA = _student("abgabe-01", "Anna Müller", "Anna_Müller.pdf")


def test_known_name_is_a_nachscan_other_names_are_new():
    plan = _plan(_exam(ANNA), "Ben", "anna  müller", "Anna Müller")
    assert [new.filename for new in plan.new_files] == ["Ben.pdf"] and plan.problems == ()
    assert [(append.student, append.page_ranges) for append in plan.appends] == [(ANNA, ((2, 2), (3, 3)))]


def test_person_is_found_by_file_name_when_shown_with_underscore():
    shown_as_stem = _student("anna-müller", "Anna_Müller", "Anna_Müller.pdf")
    assert find_students([shown_as_stem], "Anna Müller") == [shown_as_stem]
    assert find_students([shown_as_stem], "") == [] and find_students([shown_as_stem], "???") == []


@pytest.mark.parametrize(("students", "names", "expected"), [
    ([_student("a", "Anna", "Anna.pdf"), _student("b", "Anna", "Anna_2.pdf")], ["Anna"], "passt auf mehrere Abgaben: Anna.pdf, Anna_2.pdf"),
    ([ANNA], ["Anna Müller", "Anna Müller?"], "meinen beide Anna Müller"),
    ([_student("a", "Anna", "Anna.pdf", stats_report_appended=True)], ["Anna"], "Auswertungsseite zuerst entfernen"),
    ([ANNA], ["Abgabe 01"], "gleiche Kennung wie Anna Müller"),
])
def test_unclear_names_are_problems(students, names, expected):
    problems = _plan(_exam(*students), *names).problems
    assert len(problems) == 1 and expected in problems[0]


def test_applying_sets_page_counts_new_persons_and_standard_pages():
    exam = _exam(ANNA, _student("cem", "Cem", "Cem.pdf"))
    apply_exam_import(exam, _plan(exam, "Anna Müller", "Ben Öz"), {"Anna_Müller.pdf": 4})
    assert [(s.display_name, s.pdf_page_count) for s in exam.students] == [("Anna Müller", 4), ("Cem", 3), ("Ben Öz", 1)]
    assert exam.standard_page_count == 1
