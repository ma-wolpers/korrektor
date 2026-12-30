"""Zuschnitt with a known task list: references resolve from it (pure, no GUI).

`planned_tasks` is the one source of what the exam is known to consist of: the
catalog of the linked Blattwerk exam (`ExamProject.catalog_link`), else the list
the user typed (`ExamProject.task_plan`). It never creates tasks by itself - a
task still comes into being when a region names it (tasks without a region are
pruned, `task_regions.prune_orphan_tasks`). It only fills what the user leaves
out:

- **Whole tasks:** `reference_codes` adds the planned codes to the exam's, so
  `task_spec.expand_main_task_references` turns ``2`` into ``2A; 2B`` even
  before any of them exists.
- **Points:** `with_planned_points` gives a reference without points to a code
  that is not yet a task of the exam the planned points and bonus marker.
  It runs once, in the single region write path
  (`UiIntentControllerRegionsMixin.upsert_region_immediate`), never while the
  text is edited - so the editor keeps showing ``2A``, not ``2A:2``.
- **Deviations:** explicit points are allowed even if the `.kbw` says
  otherwise; `catalog_deviations` names them so the GUI can show the kbw value
  (hint below the checklist and in the status line).

Existing tasks keep their own points here; differences between them and a
re-read catalog are handled by "Aus Blattwerk neu einlesen" (`catalog_sync`).
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Decimal

from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.task_spec import TaskSpec, main_task_of, task_sort_key

_EPSILON = 1e-9


@dataclass(frozen=True, slots=True)
class PlannedEntry:
    """One code of the known task list: points (``None``: not known), bonus, its main task and that task's title ("" if typed)."""

    code: str
    points: float | None
    bonus: bool
    task: str
    title: str


def planned_tasks(exam: ExamProject) -> list[PlannedEntry]:
    """The tasks the exam is known to have, in sheet order: Blattwerk's catalog, else the typed list, else nothing."""
    if exam.catalog_link is not None:
        return [
            PlannedEntry(item.code, None if item.points is None else float(item.points), item.bonus, item.task, item.task_title)
            for item in exam.catalog_link.catalog.tasks
        ]
    return [PlannedEntry(item.code, item.points, item.bonus, main_task_of(item.code), "") for item in exam.task_plan]


@dataclass(frozen=True, slots=True)
class ChecklistEntry:
    """One tickable code: points and bonus as saving would produce them (``points=None``: the task list has none)."""

    code: str
    points: float | None
    bonus: bool


@dataclass(frozen=True, slots=True)
class ChecklistGroup:
    """Codes of one planned task (``task`` = its number, ``title`` from the `.kbw`), or ``task=None`` for the exam's own tasks."""

    task: str | None
    title: str
    entries: tuple[ChecklistEntry, ...]


@dataclass(frozen=True, slots=True)
class CatalogDeviation:
    """An explicit entry whose points or bonus marker differ from the `.kbw`."""

    code: str
    points: float
    bonus: bool
    catalog_points: Decimal
    catalog_bonus: bool


def reference_codes(exam: ExamProject) -> list[str]:
    """Codes a reference without points may name: the exam's tasks, then planned codes not among them.

    Used as ``existing_codes`` of `expand_main_task_references`, so a whole
    task (``2``) expands to its planned subtasks as well as to existing ones.
    """
    codes = [task.code for task in exam.tasks]
    known = set(codes)
    return codes + [item.code for item in planned_tasks(exam) if item.code not in known]


def with_planned_points(exam: ExamProject, specs: Iterable[TaskSpec]) -> list[TaskSpec]:
    """Fill points and bonus of references to codes that only the task list knows (order kept).

    A spec keeps its own values if it has points, names an existing task of
    the exam (which keeps its points), or the list has no points for it; the
    last one stays "unknown" for `plan_task_changes` exactly as without a list.
    """
    existing = {task.code for task in exam.tasks}
    planned = {item.code: item for item in planned_tasks(exam) if item.points is not None and item.code not in existing}
    result = []
    for spec in specs:
        entry = planned.get(spec.code) if spec.points is None else None
        result.append(spec if entry is None else TaskSpec(spec.code, entry.points, entry.bonus))
    return result


def catalog_deviations(exam: ExamProject, specs: Iterable[TaskSpec]) -> list[CatalogDeviation]:
    """Entries with explicit points that differ from the catalog in points or bonus marker (input order)."""
    if exam.catalog_link is None:
        return []
    catalog = exam.catalog_link.catalog
    found = []
    for spec in specs:
        entry = catalog.task(spec.code) if spec.points is not None else None
        if entry is None or entry.points is None:
            continue
        if abs(float(entry.points) - spec.points) > _EPSILON or entry.bonus != spec.bonus:
            found.append(CatalogDeviation(spec.code, spec.points, spec.bonus, entry.points, entry.bonus))
    return found


def checklist_groups(exam: ExamProject) -> list[ChecklistGroup]:
    """What the Zuschnitt checklist offers: one group per planned task in sheet order, then the other exam tasks.

    An entry shows the points saving would use: the existing task's points if
    the exam already has the code, otherwise the planned ones. Without a task
    list there is a single group of the exam's tasks.
    """
    own = {task.code: task for task in exam.tasks}
    groups: list[ChecklistGroup] = []
    listed: set[str] = set()
    for item in planned_tasks(exam):
        group = groups.pop() if groups and groups[-1].task == item.task else ChecklistGroup(item.task, item.title, ())
        task = own.get(item.code)
        entry = ChecklistEntry(item.code, item.points, item.bonus) if task is None else ChecklistEntry(item.code, task.max_points, task.is_bonus)
        groups.append(ChecklistGroup(group.task, group.title, (*group.entries, entry)))
        listed.add(item.code)
    rest = sorted((task for task in exam.tasks if task.code not in listed), key=lambda task: task_sort_key(task.code))
    if rest:
        groups.append(ChecklistGroup(None, "", tuple(ChecklistEntry(task.code, task.max_points, task.is_bonus) for task in rest)))
    return groups
