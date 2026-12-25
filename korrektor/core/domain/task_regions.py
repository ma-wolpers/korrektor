"""Tasks and the regions that hold them (schema v2, pure functions).

Binding rules (see ARCHITEKTUR "Aufgaben und Bereiche"):

- `ExamProject.tasks` is the only source of task codes and points; regions
  reference codes via ``task_codes``. A task may sit in any number of
  regions (Superseiten and Einzelseiten).
- A Superseiten-Bereich may only lie on a place that exists for **every** student
  (``page_number <= shared_page_limit``; there or known to be missing) and whose
  page at least one student has (`shared_page_problem`); checked when a region is created
  or changed and before the Scan-Werkstatt applies edits. Existing data that
  violates it is reported, never fatal (`superseiten_page_violations`).
- Consistency cleanup after a region change (`cleanup_after_region_change`):
  marks whose region is gone, or whose non-empty ``task_code`` is no longer
  in their region, are removed; "Fertig" entries of tasks that no longer
  exist are removed. Marks with an empty ``region_id`` (legacy, resolved by
  position) and marks with an empty ``task_code`` (Supersymbol, grade
  superposition) are kept. Comments and CSV scores are never touched.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from korrektor.core.domain.models import ExamProject, RegionAssignment, StudentExam, TaskDefinition
from korrektor.core.domain.task_spec import TaskSpec, task_sort_key


def task_by_code(exam: ExamProject) -> dict[str, TaskDefinition]:
    """``{CODE: TaskDefinition}`` of the exam's tasks."""
    return {task.code: task for task in exam.tasks}


def tasks_of_region(exam: ExamProject, region: RegionAssignment) -> list[TaskDefinition]:
    """The region's tasks in natural order (unknown codes skipped)."""
    lookup = task_by_code(exam)
    return [lookup[code] for code in sorted(region.task_codes, key=task_sort_key) if code in lookup]


def superseiten_regions(exam: ExamProject) -> list[RegionAssignment]:
    """Regions shared by all students (Zuschnitt Schritt 1)."""
    return [region for region in exam.regions if not region.student_pdf]


def single_page_regions(exam: ExamProject, pdf_filename: str | None = None) -> list[RegionAssignment]:
    """Einzelseiten-Bereiche, optionally only those of one student's PDF."""
    return [region for region in exam.regions if region.student_pdf and (pdf_filename is None or region.student_pdf == pdf_filename)]


def student_has_region(student: StudentExam, region: RegionAssignment) -> bool:
    """Whether ``region`` shows something of ``student``: their own Einzelseite, or a Superseiten-Bereich on a page they have."""
    if region.student_pdf:
        return region.student_pdf == student.pdf_filename
    return student.has_page(region.page_number)


def regions_for_task(exam: ExamProject, code: str, student: StudentExam | None) -> list[RegionAssignment]:
    """All regions of task ``code`` for one student: Superseiten + that student's Einzelseiten, by page and top edge.

    Superseiten regions on pages the student does not have (missing in the
    scan, or legacy data violating the shared-page rule) are skipped.
    ``student=None``: every Superseiten region, whoever has the page.
    """
    code = code.strip().upper()
    found = [
        region
        for region in exam.regions
        if code in region.task_codes
        and (not region.student_pdf if student is None else student_has_region(student, region))
    ]
    return sorted(found, key=lambda region: (region.page_number, region.box.y0, region.box.x0, region.region_id))


def absent_tasks(exam: ExamProject, student: StudentExam, scores_by_task: Mapping[str, float]) -> list[str]:
    """Codes of the tasks this person does not have, in the order of ``exam.tasks`` - the one rule for "entfällt".

    A task is absent if none of its regions shows a page of the person and no
    points are recorded for it. Such a task is skipped in the correction and
    counts neither for the points nor for the maximum (user decision
    2026-12-25). Recorded points always win, so nothing entered - e.g. from the paper -
    is ever left out. A task without any region at all is not absent: it was
    not cut out yet, for nobody.
    """
    own: set[str] = set()
    somewhere: set[str] = set()
    for region in exam.regions:
        somewhere.update(region.task_codes)
        if student_has_region(student, region):
            own.update(region.task_codes)
    return [task.code for task in exam.tasks if task.code in somewhere - own and task.code not in scores_by_task]


def missing_task_pages(exam: ExamProject, code: str, student: StudentExam) -> list[int]:
    """Places with a Superseiten-Bereich of ``code`` whose page this person's scan lacks (ascending)."""
    code = code.strip().upper()
    return sorted({region.page_number for region in superseiten_regions(exam) if code in region.task_codes and not student_has_region(student, region)})


def shared_page_limit(exam: ExamProject) -> int:
    """Highest page number that is a place of every student, present or known missing (0 without students)."""
    return min((student.place_count for student in exam.students), default=0)


def region_label(region: RegionAssignment) -> str:
    """Display label of a region ("A"), else its id."""
    return region.assigned_area_codes[0] if region.assigned_area_codes else region.region_id


def shared_page_problem(exam: ExamProject, page_number: int) -> str | None:
    """Why ``page_number`` cannot carry a Superseiten-Bereich (rule A4), as a German relative clause, or ``None``.

    A page known to be missing in someone's scan is fine: that person simply has
    no Bereich there. A person whose PDF just ends earlier is not - nobody has
    said yet which of their pages are missing.
    """
    without = [student.display_name for student in exam.students if student.place_count < page_number]
    if without:
        return f"die {', '.join(without)} nicht hat"
    if exam.students and not any(student.has_page(page_number) for student in exam.students):
        return "die in allen Scans fehlt"
    return None


def superseiten_page_violations(exam: ExamProject) -> list[str]:
    """German descriptions of Superseiten-Bereiche that violate rule A4 (`shared_page_problem`)."""
    return [
        f"Bereich {region_label(region)} liegt auf Seite {region.page_number}, {problem}"
        for region in superseiten_regions(exam)
        if (problem := shared_page_problem(exam, region.page_number))
    ]


def next_free_label(used: set[str]) -> str:
    """Next display label A, B, ..., Z, AA, AB, ... not in ``used`` (upper case)."""
    index = 0
    while True:
        label, value = "", index
        while True:
            value, remainder = divmod(value, 26)
            label = chr(ord("A") + remainder) + label
            if value == 0:
                break
            value -= 1
        if label not in used:
            return label
        index += 1


def sort_tasks(exam: ExamProject) -> None:
    """Keep ``exam.tasks`` in natural code order (in place)."""
    exam.tasks.sort(key=lambda task: task_sort_key(task.code))


def prune_orphan_tasks(exam: ExamProject) -> list[str]:
    """Remove tasks no region references any more (in place); return their codes."""
    referenced = {code for region in exam.regions for code in region.task_codes}
    removed = [task.code for task in exam.tasks if task.code not in referenced]
    exam.tasks = [task for task in exam.tasks if task.code in referenced]
    return removed


@dataclass(frozen=True)
class TaskChangePlan:
    """What saving a task input would do to `ExamProject.tasks`.

    ``new``: codes to create with points; ``changed``: ``(code, old, new)``
    points of existing tasks; ``unknown``: codes without points that do not
    exist yet (an error - points are needed to create a task);
    ``bonus_changed``: ``(code, old, new)`` bonus flag of existing tasks given with
    points (a reference without points never changes the flag).
    """

    new: tuple[tuple[str, float], ...]
    changed: tuple[tuple[str, float, float], ...]
    unknown: tuple[str, ...]
    bonus_changed: tuple[tuple[str, bool, bool], ...] = ()


def plan_task_changes(exam: ExamProject, specs: list[TaskSpec]) -> TaskChangePlan:
    """Compare a parsed task input against the exam's tasks (nothing is changed)."""
    lookup = task_by_code(exam)
    new, changed, unknown, bonus_changed = [], [], [], []
    for spec in specs:
        existing = lookup.get(spec.code)
        if existing is None and spec.points is None:
            unknown.append(spec.code)
        elif existing is None:
            new.append((spec.code, float(spec.points)))
        elif spec.points is not None:
            if abs(existing.max_points - spec.points) > 1e-9:
                changed.append((spec.code, existing.max_points, float(spec.points)))
            if existing.is_bonus != spec.bonus:
                bonus_changed.append((spec.code, existing.is_bonus, spec.bonus))
    return TaskChangePlan(tuple(new), tuple(changed), tuple(unknown), tuple(bonus_changed))


def cleanup_after_region_change(exam: ExamProject) -> list[str]:
    """Remove marks and "Fertig" entries that a region/task change made invalid (in place); describe them."""
    regions = {region.region_id: region for region in exam.regions}
    names = {student.pdf_filename: student.display_name for student in exam.students}
    removed: list[str] = []
    kept = []
    for mark in exam.pdf_annotations:
        region = regions.get(mark.region_id) if mark.region_id else None
        invalid = bool(mark.region_id) and (region is None or (mark.task_code and mark.task_code not in region.task_codes))
        if invalid:
            removed.append(f"Symbol „{mark.content}“ bei {names.get(mark.student_pdf, mark.student_pdf)} (Seite {mark.page_number})")
        else:
            kept.append(mark)
    exam.pdf_annotations = kept
    codes = {task.code for task in exam.tasks}
    exam.person_task_completions = [item for item in exam.person_task_completions if item.task_code in codes]
    return removed


def annotation_problems(exam: ExamProject) -> list[str]:
    """Marks violating the reference invariants (for reports and tests; empty after a cleanup)."""
    probe = ExamProject.from_dict(exam.to_dict())
    return cleanup_after_region_change(probe)
