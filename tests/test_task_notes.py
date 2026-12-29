"""The note on a whole task (schema v7): what is stored, and that no name survives the deletion of the persons."""

from __future__ import annotations

import random

from anonymization_fixtures import build_exam_folder
from test_exam_erasure import repositories  # noqa: F401  (fixture)

from korrektor.adapters.gui.retention_texts import review_texts
from korrektor.core.domain.exam_anonymization import anonymize_exam
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.schema_migration import migrate_schema
from korrektor.core.domain.task_notes import TaskNote, names_for_class, notes_from_dict
from korrektor.infrastructure.rendering.mark_renderer import mark_size_pt


def _exam(**notes: TaskNote) -> ExamProject:
    now = "2026-12-29T08:00:00.000000Z"
    return ExamProject("e", "Mathe", ".", now, now, 1, task_notes={code.lstrip("_"): note for code, note in notes.items()})


def test_a_note_belongs_to_a_task_code_and_an_empty_one_is_not_stored():
    raw = _exam(_1a=TaskNote("  Rechenweg üben  ", True), _1B=TaskNote("  ", True)).to_dict()
    assert raw["task_notes"] == {"1A": {"text": "Rechenweg üben", "for_class": True}}
    assert ExamProject.from_dict(raw).task_notes == {"1A": TaskNote("Rechenweg üben", True)}


def test_damaged_notes_are_left_out_and_nothing_goes_to_the_class_by_accident():
    assert notes_from_dict(None) == notes_from_dict([1]) == notes_from_dict({"1A": "Text", "": {"text": "x"}, "2": {}}) == {}
    assert notes_from_dict({"1a": {"text": "Üben", "for_class": "ja"}}) == {"1A": TaskNote("Üben", False)}


def test_a_v6_file_only_gets_the_new_version():
    raw = _exam().to_dict()
    del raw["task_notes"]
    raw["schema_version"] = 6
    assert migrate_schema(dict(raw)) == raw | {"schema_version": 7}
    assert ExamProject.from_dict(migrate_schema(raw)).task_notes == {}


def test_names_in_a_note_go_with_the_persons_and_the_text_is_shown_before(repositories, tmp_path):  # noqa: F811
    notes = {"1A": TaskNote("Annika erklärt es noch einmal", True), "2": TaskNote("Graphen üben")}
    exam = repositories[0].load_exam(build_exam_folder(repositories, tmp_path, task_notes=notes))
    result = anonymize_exam(exam, mark_size_pt, rng=random.Random(1))
    assert result.exam.task_notes == {"1A": TaskNote("[Name] erklärt es noch einmal", True), "2": notes["2"]}
    assert "Notiz zur ganzen Aufgabe 1A" in [hit.place for hit in result.replaced_names]
    assert "Graphen üben" in dict(review_texts(result))["Übrige Kommentare"]


def test_only_the_text_for_the_class_is_checked_for_names():
    names = ["Annika Berg", "Tom"]
    assert names_for_class(TaskNote("Annika und Annika, Toms Weg", True), names) == ("Annika", "Toms")
    assert names_for_class(TaskNote("Annika", False), names) == names_for_class(TaskNote("Tomaten", True), names) == ()
