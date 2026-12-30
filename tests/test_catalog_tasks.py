"""Zuschnitt from a linked Blattwerk catalog: reference resolution, points on save, deviations, checklist groups."""

from __future__ import annotations

from decimal import Decimal

from catalog_fixtures import catalog_data
from test_upsert_region_immediate import _reload, _setup, dialogs  # noqa: F401 - fixture

from korrektor.adapters.gui import blattwerk_texts
from korrektor.core.domain.grading_catalog import CatalogLink
from korrektor.core.domain.catalog_sync import apply_catalog, catalog_changes
from korrektor.core.domain.catalog_tasks import (
    CatalogDeviation,
    catalog_deviations,
    checklist_groups,
    planned_tasks,
    reference_codes,
    with_planned_points,
)
from korrektor.core.domain.models import ExamProject, PlannedTask, TaskDefinition
from korrektor.core.domain.task_spec import TaskSpec, expand_main_task_references


def _exam(*tasks: TaskDefinition, linked: bool = True) -> ExamProject:
    """An exam with ``tasks``; linked to the synthetic catalog 1A (2 P), 1B (3 P), 2 (2 P)."""
    return ExamProject(
        exam_id="e",
        exam_name="Probe",
        folder_path="x",
        created_at="t",
        updated_at="t",
        standard_page_count=1,
        tasks=list(tasks),
        catalog_link=CatalogLink("probe.kbw", "t", catalog_data()) if linked else None,
    )


def test_whole_task_reference_expands_to_catalog_subtasks_before_they_exist():
    exam = _exam(TaskDefinition(code="7A", name="7A", max_points=1.0))
    assert reference_codes(exam) == ["7A", "1A", "1B", "2"]
    expanded = expand_main_task_references([TaskSpec("1", None), TaskSpec("2", None)], reference_codes(exam))
    assert expanded == [TaskSpec("1A", None), TaskSpec("1B", None), TaskSpec("2", None)]
    assert reference_codes(_exam(TaskDefinition(code="7A", name="7A", max_points=1.0), linked=False)) == ["7A"]


def test_points_come_from_the_catalog_only_for_codes_the_exam_does_not_have():
    exam = _exam(TaskDefinition(code="1A", name="1A", max_points=5.0))
    specs = [TaskSpec("1A", None), TaskSpec("1B", None), TaskSpec("2", 4.0), TaskSpec("9", None)]
    assert with_planned_points(exam, specs) == [
        TaskSpec("1A", None),  # existing task keeps its own points
        TaskSpec("1B", 3.0),
        TaskSpec("2", 4.0),  # explicit points win
        TaskSpec("9", None),  # unknown everywhere: stays a reference (reported when saving)
    ]
    assert with_planned_points(_exam(linked=False), [TaskSpec("1B", None)]) == [TaskSpec("1B", None)]


def test_catalog_without_points_leaves_the_reference_unknown():
    raw = catalog_data()
    raw["tasks"][1]["points"] = None
    exam = _exam()
    exam.catalog_link = CatalogLink("probe.kbw", "t", raw)
    assert with_planned_points(exam, [TaskSpec("1B", None)]) == [TaskSpec("1B", None)]


def test_deviations_name_explicit_points_and_bonus_that_differ_from_the_kbw():
    exam = _exam()
    specs = [TaskSpec("1A", 2.0), TaskSpec("1B", 4.0), TaskSpec("2", 2.0, bonus=True), TaskSpec("9", 1.0), TaskSpec("1A", None)]
    found = catalog_deviations(exam, specs)
    assert found == [
        CatalogDeviation("1B", 4.0, False, Decimal("3"), False),
        CatalogDeviation("2", 2.0, True, Decimal("2"), False),
    ]
    assert blattwerk_texts.deviations_text(found) == "Anders als in Blattwerk: 1B 4 P (kbw 3 P), 2 2 P Bonus (kbw 2 P)"
    assert blattwerk_texts.deviations_text([]) == ""


def test_checklist_groups_catalog_tasks_then_the_exams_other_tasks():
    exam = _exam(TaskDefinition(code="1B", name="1B", max_points=4.0), TaskDefinition(code="7A", name="7A", max_points=1.0, is_bonus=True))
    groups = checklist_groups(exam)
    assert [(group.task, group.title) for group in groups] == [("1", "Schleifen"), ("2", "Beispiele"), (None, "")]
    assert [(entry.code, entry.points, entry.bonus) for entry in groups[0].entries] == [("1A", 2.0, False), ("1B", 4.0, False)]
    assert [entry.code for entry in groups[2].entries] == ["7A"] and groups[2].entries[0].bonus
    unlinked = checklist_groups(_exam(TaskDefinition(code="7A", name="7A", max_points=1.0), linked=False))
    assert [(group.task, [entry.code for entry in group.entries]) for group in unlinked] == [(None, ["7A"])]


def test_saving_a_region_takes_catalog_points_and_reports_deviations(tmp_path, dialogs):  # noqa: F811
    controller, exam = _setup(tmp_path)
    exam.catalog_link = CatalogLink("probe.kbw", "t", catalog_data())
    controller._deps.exam_repository.save_exam(exam)
    exam = _reload(controller)

    updated = controller.upsert_region_immediate(
        exam=exam, student_pdf="", page_number=1, box=(0, 200, 100, 300), task_specs=[TaskSpec("1B", None), TaskSpec("2", 3.0)]
    )
    assert updated is not None and not dialogs["errors"]
    points = {task.code: (task.max_points, task.is_bonus, task.name) for task in _reload(controller).tasks}
    assert points["1B"] == (3.0, False, "1B") and points["2"] == (3.0, False, "2")
    assert points["1A"] == (5.0, False, "1A")  # existing task untouched by the catalog
    assert "Anders als in Blattwerk: 2 3 P (kbw 2 P)" in controller._app.status_messages[-1]


def test_a_typed_task_list_works_like_a_catalog_and_survives_saving():
    exam = _exam(TaskDefinition(code="7A", name="7A", max_points=1.0), linked=False)
    exam.task_plan = [PlannedTask("1A", 2.0), PlannedTask("1B", 1.5, True), PlannedTask("2")]
    exam = ExamProject.from_dict(exam.to_dict())

    assert reference_codes(exam) == ["7A", "1A", "1B", "2"]
    assert with_planned_points(exam, [TaskSpec("1B", None), TaskSpec("2", None)]) == [TaskSpec("1B", 1.5, True), TaskSpec("2", None)]
    assert [(group.task, [entry.code for entry in group.entries]) for group in checklist_groups(exam)] == [("1", ["1A", "1B"]), ("2", ["2"]), (None, ["7A"])]


def test_a_linked_blattwerk_exam_replaces_the_typed_list():
    exam = _exam()
    exam.task_plan = [PlannedTask("9", 1.0)]
    assert [entry.code for entry in planned_tasks(exam)] == ["1A", "1B", "2"]

    unlinked = _exam(linked=False)
    unlinked.task_plan = [PlannedTask("9", 1.0)]
    link = exam.catalog_link
    linked = apply_catalog(unlinked, link, catalog_changes(unlinked, link.catalog, {}), take_points=False)
    assert linked.task_plan == [] and unlinked.task_plan == [PlannedTask("9", 1.0)]
