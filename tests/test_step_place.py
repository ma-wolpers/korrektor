"""Where an undo step was made: derived from two snapshots, named with today's names (pure)."""

from __future__ import annotations

from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.models import ExamProject, PdfAnnotation, RegionAssignment, RegionBox, StudentExam, TaskDefinition
from korrektor.core.domain.step_place import StepPlace


def _mark(mark_id: str, pdf: str, **values) -> PdfAnnotation:
    base = dict(page_number=1, annotation_type=MarkKind.SYMBOL.value, content="✓", color_hex="#d62828", x=10.0, y=20.0, task_code="1A", region_id="r")
    return PdfAnnotation(annotation_id=mark_id, student_pdf=pdf, **{**base, **values})


def _exam(*marks: PdfAnnotation) -> ExamProject:
    return ExamProject(
        exam_id="e", exam_name="Mathe", folder_path="x", created_at="", updated_at="", standard_page_count=1,
        students=[StudentExam("anna", "Anna", "Anna.pdf", 1), StudentExam("ben", "Ben", "Ben.pdf", 1)],
        regions=[RegionAssignment("r", "", 1, RegionBox(0, 0, 100, 100), ["1A", "1B"], ["A"])],
        tasks=[TaskDefinition(code, code, 1.0) for code in ("1A", "1B", "2")],
        pdf_annotations=list(marks),
    )


def _place(before: ExamProject, after: ExamProject) -> StepPlace:
    return StepPlace.of_marks(after, before.to_dict(), after.to_dict())


def test_only_changed_marks_count_and_a_deleted_one_keeps_its_old_state():
    kept, moved, gone = _mark("kept", "Anna.pdf"), _mark("moved", "Ben.pdf"), _mark("gone", "Ben.pdf", x=33.0, task_code="1B")
    place = _place(_exam(kept, moved, gone), _exam(kept, _mark("moved", "Ben.pdf", x=70.0)))

    assert {mark.annotation_id: mark.x for mark in place.marks} == {"moved": 70.0, "gone": 33.0}
    assert place.student_ids == ("ben",) and set(place.task_codes) == {"1A", "1B"} and place.result_pages == ()


def test_a_mark_is_visible_under_every_task_of_its_bereich():
    after = _exam(_mark("new", "Anna.pdf"))
    assert _place(_exam(), after).visible_under(after) == {"1A", "1B"}


def test_the_text_follows_a_renamed_person_and_counts_several():
    after = _exam(_mark("a", "Anna.pdf"))
    place = _place(_exam(), after)
    assert place.text(after) == "Anna, 1A"
    after.students[0].display_name = "Annika"
    assert place.text(after) == "Annika, 1A"

    both = _exam(_mark("a", "Anna.pdf"), _mark("b", "Ben.pdf"))
    assert _place(_exam(), both).text(both) == "2 Personen, 1A"


def test_a_seitenmarke_is_named_by_its_page():
    after = _exam(_mark("a", "Anna.pdf", page_number=3, page_level=True, task_code="", region_id=""))
    place = _place(_exam(), after)
    assert place.text(after) == "Anna, Seite 3" and place.result_pages == (3,)


def test_many_tasks_are_counted_and_a_person_who_is_gone_has_no_name():
    exam = _exam()
    assert StepPlace("e", ("anna",), ("1A", "1B", "2", "3")).text(exam) == "Anna, 4 Aufgaben"
    assert StepPlace("e", ("cleo",), ("1A",)).text(exam) == "1 Person, 1A"
