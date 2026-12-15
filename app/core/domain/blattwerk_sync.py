"""Linking or re-reading a Blattwerk exam: what changes for an exam that is already in use (pure).

A new catalog (first link, or "Aus Blattwerk neu einlesen") never changes
anything silently. `catalog_changes` lists what differs from the exam's
state; the GUI shows it (`blattwerk_texts.catalog_changes_text`) and
`apply_catalog` performs exactly what was confirmed:

* **changed**: tasks of the exam (`ExamProject.tasks`) whose points or bonus
  flag differ from the new catalog. Taken over only on request
  (``take_points``); task names stay (they are the codes, `region_edit`).
* **over_max**: recorded points above a task's new maximum - listed for
  re-checking, never changed automatically.
* **missing**: tasks of the exam that the new catalog does not know; they
  simply stay ordinary tasks.
* **retick**: codes whose expectations changed (or that had no catalog
  before) while ticks exist - their ticks no longer mean the same
  expectations and are dropped; the recorded points stay as they are.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.domain.blattwerk_catalog import BlattwerkCatalog, BlattwerkLink
from app.core.domain.models import ExamProject


@dataclass(frozen=True, slots=True)
class TaskChange:
    """Points/bonus of one exam task before and after (``new_points`` from the catalog)."""

    code: str
    old_points: float
    new_points: float
    old_bonus: bool
    new_bonus: bool


@dataclass(frozen=True, slots=True)
class CatalogChanges:
    """Everything a new catalog would change or affect (see module docstring)."""

    changed: tuple[TaskChange, ...] = ()
    over_max: tuple[tuple[str, str, float, float], ...] = ()
    missing: tuple[str, ...] = ()
    retick: tuple[str, ...] = ()

    @property
    def needs_decision(self) -> bool:
        """True when the user must choose whether the exam's points follow the catalog."""
        return bool(self.changed)

    @property
    def is_empty(self) -> bool:
        return not (self.changed or self.over_max or self.missing or self.retick)


def catalog_changes(exam: ExamProject, new: BlattwerkCatalog, scores: dict[str, dict[str, float]]) -> CatalogChanges:
    """Compare ``exam`` (its tasks, ticks and current catalog) with the catalog ``new``.

    ``scores``: recorded points ``{student_id: {code: points}}`` (score
    repository), used for ``over_max``.
    """
    old = exam.blattwerk.catalog if exam.blattwerk is not None else None
    changed, missing, over_max = [], [], []
    for task in exam.tasks:
        entry = new.task(task.code)
        if entry is None:
            missing.append(task.code)
            continue
        if entry.points is None:
            continue
        new_points = float(entry.points)
        if new_points == task.max_points and entry.bonus == task.is_bonus:
            continue
        changed.append(TaskChange(task.code, task.max_points, new_points, task.is_bonus, entry.bonus))
        over_max.extend(
            (student, task.code, points[task.code], new_points)
            for student, points in sorted(scores.items())
            if task.code in points and points[task.code] > new_points
        )
    ticked = sorted({code for codes in exam.expectation_ticks.values() for code in codes})
    retick = [code for code in ticked if old is None or _expectations(old, code) != _expectations(new, code)]
    return CatalogChanges(tuple(changed), tuple(over_max), tuple(missing), tuple(retick))


def _expectations(catalog: BlattwerkCatalog, code: str):
    entry = catalog.task(code)
    return entry.expectations if entry is not None else None


def apply_catalog(exam: ExamProject, link: BlattwerkLink, changes: CatalogChanges, *, take_points: bool) -> ExamProject:
    """A copy of ``exam`` with ``link``; changed points/bonus taken over if ``take_points``; outdated ticks dropped."""
    result = ExamProject.from_dict(exam.to_dict())
    result.blattwerk = link
    if take_points:
        by_code = {change.code: change for change in changes.changed}
        for task in result.tasks:
            change = by_code.get(task.code)
            if change is not None:
                task.max_points, task.is_bonus = change.new_points, change.new_bonus
    drop = set(changes.retick)
    result.expectation_ticks = {
        student: kept for student, codes in result.expectation_ticks.items() if (kept := {code: ticks for code, ticks in codes.items() if code not in drop})
    }
    return result


def unlink(exam: ExamProject) -> ExamProject:
    """A copy of ``exam`` without Blattwerk exam; ticks are dropped too (they only mean something with a catalog)."""
    result = ExamProject.from_dict(exam.to_dict())
    result.blattwerk, result.expectation_ticks = None, {}
    return result
