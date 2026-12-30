"""Linking or re-reading a Blattwerk exam: what changes for an exam that is already in use (pure).

A new catalog (first link, or "Aus Blattwerk neu einlesen") never changes
anything silently. `catalog_changes` lists what differs from the exam's
state; the GUI asks the open questions (`with_answers`), shows the rest
(`blattwerk_texts.catalog_changes_text`) and `apply_catalog` performs exactly
what was confirmed:

* **changed**: tasks of the exam (`ExamProject.tasks`) whose points or bonus
  flag differ from the new catalog. Taken over only on request
  (``take_points``); task names stay (they are the codes, `region_edit`).
* **over_max**: recorded points above a task's new maximum - listed for
  re-checking, never changed automatically.
* **missing**: tasks of the exam that the new catalog does not know; they
  simply stay ordinary tasks.
* **pairs** / **questions**: ticks follow their expectation
  (`expectation_remap`). Word-identical expectations are paired
  automatically, even in a new order; a ticked expectation without such a
  partner is a question: reworded (ticks stay) or new / replaced (ticks
  dropped). Ticks dropped this way make the person's task "not finished"
  again; the points then follow the remaining ticks (`tick_scores`).
  After editing in the Korrektor itself (``known_pairs``) nothing is guessed
  or asked: the editor knows which expectation is which. A ticked one that was
  deleted, or has no points any more, is **removed**.
* **dropped**: ticked codes whose ticks cannot follow at all - no catalog
  before (first link), the code is gone, or its new expectations cannot
  score it (`checklist_problem`). All their ticks are dropped, the recorded
  points stay as they are (they become points typed by hand).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace

from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.grading_catalog import GradingCatalog, Expectation
from korrektor.core.domain.expectation_remap import RemapQuestion, auto_pairs, questions_for, remap_ticks
from korrektor.core.domain.expectation_scoring import awarded, checklist_problem
from korrektor.core.domain.models import ExamProject


@dataclass(frozen=True, slots=True)
class TaskChange:
    """Points/bonus of one exam task before and after (``new_points`` from the catalog)."""

    code: str
    old_points: float
    new_points: float
    old_bonus: bool
    new_bonus: bool


@dataclass(frozen=True, slots=True)
class LostExpectation:
    """A ticked expectation whose ticks are dropped: ``old`` as it was, ``ticked_by`` = number of people."""

    code: str
    old: Expectation
    ticked_by: int


@dataclass(frozen=True, slots=True)
class CatalogChanges:
    """Everything a new catalog would change or affect (see module docstring).

    ``pairs``: code -> automatic old index -> new index, for every ticked code
    whose ticks can follow. ``answers``: ``(code, old index)`` -> chosen new
    index or ``None`` (new / replaced), set by `with_answers`; an unanswered
    question counts as ``None``. ``removed``: ticked expectations known to be
    gone (``known_pairs``), nothing to ask.
    """

    changed: tuple[TaskChange, ...] = ()
    over_max: tuple[tuple[str, str, float, float], ...] = ()
    missing: tuple[str, ...] = ()
    dropped: tuple[str, ...] = ()
    pairs: dict[str, dict[int, int]] = field(default_factory=dict)
    questions: tuple[RemapQuestion, ...] = ()
    answers: dict[tuple[str, int], int | None] = field(default_factory=dict)
    removed: tuple[LostExpectation, ...] = ()

    @property
    def needs_decision(self) -> bool:
        """True when the user must choose whether the exam's points follow the catalog."""
        return bool(self.changed)

    @property
    def lost(self) -> tuple[LostExpectation, ...]:
        """Every ticked expectation whose ticks are dropped: ``removed`` and the questions answered "new / replaced"."""
        replaced = (question for question in self.questions if self.answers.get((question.code, question.old.index)) is None)
        return (*self.removed, *(LostExpectation(question.code, question.old, question.ticked_by) for question in replaced))

    @property
    def moved(self) -> tuple[str, ...]:
        """Codes whose kept ticks change their index (reordered or reworded expectations)."""
        return tuple(code for code in sorted(self.pairs) if any(old != new for old, new in self.mapping(code).items()))

    def mapping(self, code: str) -> dict[int, int]:
        """Old index -> new index of ``code``: the automatic pairs plus the answered rewordings."""
        result = dict(self.pairs.get(code, {}))
        result.update({old: new for (owner, old), new in self.answers.items() if owner == code and new is not None})
        return result

    @property
    def is_empty(self) -> bool:
        return not (self.changed or self.over_max or self.missing or self.dropped or self.questions or self.removed or self.moved)


def catalog_changes(
    exam: ExamProject,
    new: GradingCatalog,
    scores: dict[str, dict[str, float]],
    known_pairs: Mapping[str, Mapping[int, int]] | None = None,
) -> CatalogChanges:
    """Compare ``exam`` (its tasks, ticks and current catalog) with the catalog ``new``.

    ``scores``: recorded points ``{student_id: {code: points}}`` (score
    repository), used for ``over_max``. ``known_pairs``: code -> old index ->
    new index where the assignment is known (`catalog_edit.known_pairs`);
    it replaces `auto_pairs` and the questions for these codes.
    """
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
    ticks = _tick_changes(exam, new, known_pairs or {})
    return replace(ticks, changed=tuple(changed), over_max=tuple(over_max), missing=tuple(missing))


def _tick_changes(exam: ExamProject, new: GradingCatalog, known_pairs: Mapping[str, Mapping[int, int]]) -> CatalogChanges:
    """What happens to the ticks of every ticked code: only ``dropped``, ``pairs``, ``questions`` and ``removed`` are set."""
    old = exam.catalog_link.catalog if exam.catalog_link is not None else None
    ticked_by: dict[str, Counter[int]] = {}
    for codes in exam.expectation_ticks.values():
        for code, ticks in codes.items():
            ticked_by.setdefault(code, Counter()).update(set(ticks))
    dropped, pairs, questions, removed = [], {}, [], []
    for code in sorted(ticked_by):
        old_entry = old.task(code) if old is not None else None
        new_entry = new.task(code)
        if old_entry is None or new_entry is None or checklist_problem(new_entry, float(new_entry.points or 0)) is not None:
            dropped.append(code)
            continue
        if code in known_pairs:
            tickable = {item.index for item in new_entry.expectations if item.points is not None}
            pairs[code] = {old_index: new_index for old_index, new_index in known_pairs[code].items() if new_index in tickable}
            removed.extend(
                LostExpectation(code, item, ticked_by[code][item.index])
                for item in old_entry.expectations
                if ticked_by[code][item.index] and item.index not in pairs[code]
            )
            continue
        pairs[code] = auto_pairs(old_entry.expectations, new_entry.expectations)
        questions.extend(questions_for(code, old_entry.expectations, new_entry.expectations, pairs[code], ticked_by[code]))
    return CatalogChanges(dropped=tuple(dropped), pairs=pairs, questions=tuple(questions), removed=tuple(removed))


def with_answers(changes: CatalogChanges, answers: Mapping[tuple[str, int], int | None]) -> CatalogChanges:
    """``changes`` with the user's answers to its questions (``None`` = new / replaced, ticks dropped)."""
    return replace(changes, answers=dict(answers))


def apply_catalog(exam: ExamProject, link: CatalogLink, changes: CatalogChanges, *, take_points: bool) -> ExamProject:
    """A copy of ``exam`` with ``link``: points/bonus taken over if ``take_points``, ticks moved or dropped.

    A typed task list goes: with a catalog that is the one source of the planned tasks.

    Ticks of ``dropped`` codes go away entirely; every other ticked code keeps
    its tick list, moved along `CatalogChanges.mapping` (a list emptied this
    way stays as a deliberate 0). Whoever loses a tick is no longer finished
    with that task. The points are not touched here: `tick_scores` says which
    ones now differ from the ticks.
    """
    result = ExamProject.from_dict(exam.to_dict())
    result.catalog_link = link
    result.task_plan = []
    if take_points:
        by_code = {change.code: change for change in changes.changed}
        for task in result.tasks:
            change = by_code.get(task.code)
            if change is not None:
                task.max_points, task.is_bonus = change.new_points, change.new_bonus
    max_points = {task.code: task.max_points for task in result.tasks}
    lost: set[tuple[str, str]] = set()
    ticks: dict[str, dict[str, list[int]]] = {}
    for student, codes in result.expectation_ticks.items():
        for code, stored in codes.items():
            entry = link.catalog.task(code)
            if code in changes.dropped or entry is None:
                lost.add((student, code))
                continue
            moved = remap_ticks(stored, changes.mapping(code), entry.expectations, max_points.get(code, float(entry.points or 0)))
            if len(moved) < len(stored):
                lost.add((student, code))
            ticks.setdefault(student, {})[code] = moved
    result.expectation_ticks = ticks
    for completion in result.person_task_completions:
        if (completion.student_id, completion.task_code) in lost:
            completion.is_finished = False
    return result


def tick_scores(exam: ExamProject, scores: Mapping[str, Mapping[str, float]]) -> list[tuple[str, str, float, float]]:
    """``(student_id, code, points, max_points)`` where the ticks give other points than recorded.

    The Abhakeliste's rule: wherever ticks are stored, the recorded points
    are the ones computed from them (`awarded`). After a new catalog that may
    no longer hold (moved or dropped ticks, changed expectation points or task
    maximum); these are the values to write. Codes the Abhakeliste cannot
    score with this exam's points (`checklist_problem`) are left alone.
    """
    tasks = {task.code: task for task in exam.tasks}
    catalog = exam.catalog_link.catalog if exam.catalog_link is not None else None
    result = []
    for student, codes in sorted(exam.expectation_ticks.items()):
        for code, ticks in sorted(codes.items()):
            task = tasks.get(code)
            entry = catalog.task(code) if catalog is not None else None
            if task is None or entry is None or checklist_problem(entry, task.max_points) is not None:
                continue
            points = float(awarded(entry.expectations, ticks, task.max_points))
            if scores.get(student, {}).get(code) != points:
                result.append((student, code, points, task.max_points))
    return result


def unlink(exam: ExamProject) -> ExamProject:
    """A copy of ``exam`` without Blattwerk exam; ticks are dropped too (they only mean something with a catalog)."""
    result = ExamProject.from_dict(exam.to_dict())
    result.catalog_link, result.expectation_ticks = None, {}
    return result
