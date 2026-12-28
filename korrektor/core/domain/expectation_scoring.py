"""Abhakeliste: points from ticked expectations, and when the list may be used (pure, no GUI).

Scoring rule (Blattwerk's, `expectation_items`): ticked shared expectations
+ the best path (sum of its ticked expectations) + min(sum of ticked
options, cap) + ticked deductions (negative), clamped to [0, maximum].
Blattwerk computes only the maximum (all ticked); this module computes the
actual score from a subset - a different function of the same rule, whose
roles come from `expectation_horizon.role_of` (the one place reading them).

**Contract check** (`checklist_problem`): the list is offered for a code
only if ticking every positive expectation gives exactly the task's points
- in the `.kbw` *and* in this exam (a deviating Zuschnitt value, e.g.
``2a:3`` against 2 P in Blattwerk, switches it off). Otherwise the points
field stays the way to score that task, with a hint naming the reason.

Ticks are stored as `Expectation.index` (manifest position), never as the
display number (`expectation_horizon`). A list may hold an index **several
times**: a counted deduction (`is_counted`, Blattwerk's "Abzug je Fehler") is
subtracted once per occurrence; every other expectation counts at most once.
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Iterable
from decimal import Decimal

from korrektor.core.domain.blattwerk_catalog import CatalogTask, Expectation, points_text
from korrektor.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, role_of

_EPSILON = Decimal("0.000001")
LERNHILFE_KIND = "lernhilfe"  # Blattwerk `expectation_kinds.LERNHILFE_KIND_KEY`: a one-off deduction


def is_counted(item: Expectation) -> bool:
    """True for a deduction counted per mistake: every deduction except the one-off Lernhilfe deduction.

    Blattwerk writes every deduction as "Abzug je Fehler"; only the Lernhilfe
    type means "used the help: once". The Abhakeliste shows these with a
    counter instead of a box (user decision).
    """
    return item.points is not None and role_of(item) == DEDUCTIONS and item.kind != LERNHILFE_KIND


def max_count(item: Expectation, maximum: Decimal | float) -> int:
    """How often a counted deduction can matter: until it alone takes all points of the task (at least 1).

    A task never drops below 0 P, so a further mistake would change nothing
    (e.g. 3 P and −0,5 P -> 6). The counter cycles back to 0 after this.
    """
    step = abs(item.points or Decimal(0))
    if step <= 0:
        return 1
    return max(1, math.ceil(Decimal(str(maximum)) / step - _EPSILON))


def with_count(ticks: Iterable[int], index: int, count: int) -> list[int]:
    """``ticks`` with ``index`` present exactly ``count`` times (sorted) - the one way ticks are changed.

    ``count`` 0 removes it, 1 ticks a box, more counts a deduction per mistake.
    """
    return sorted([item for item in ticks if item != index] + [index] * max(0, count))


def raw_total(expectations: Iterable[Expectation], ticked: Iterable[int]) -> Decimal:
    """Points of the ticked expectations by the scoring rule, not yet clamped (may be negative).

    ``ticked`` may repeat an index: counted deductions (`is_counted`) are
    subtracted per occurrence, everything else counts once.
    """
    counts = Counter(ticked)
    shared = options = deductions = Decimal(0)
    paths: dict[str, Decimal] = {}
    caps: list[Decimal] = []
    for item in expectations:
        role = role_of(item)
        if role == OPTIONS and item.cap is not None:
            caps.append(item.cap)
        if not counts[item.index] or item.points is None:
            continue
        if role == DEDUCTIONS:
            times = counts[item.index] if is_counted(item) else 1
            deductions += -abs(item.points) * times
        elif role == OPTIONS:
            options += item.points
        elif role == PATH:
            paths[item.path] = paths.get(item.path, Decimal(0)) + item.points
        else:
            shared += item.points
    capped = min(options, max(caps)) if caps else options
    return shared + max(paths.values(), default=Decimal(0)) + capped + deductions


def awarded(expectations: Iterable[Expectation], ticked: Iterable[int], maximum: Decimal | float) -> Decimal:
    """Points for ``ticked`` (expectation indices), clamped to ``[0, maximum]`` (the task's points in this exam)."""
    total = raw_total(expectations, ticked)
    return max(Decimal(0), min(Decimal(str(maximum)), total))


def full_points(expectations: Iterable[Expectation]) -> Decimal | None:
    """What all expectations together give (every one ticked, no deduction); ``None`` if none has points."""
    items = list(expectations)
    positive = [item.index for item in items if item.points is not None and role_of(item) != DEDUCTIONS]
    return raw_total(items, positive) if positive else None


def sum_problem(expectations: Iterable[Expectation], points: Decimal | None, name: str = "") -> str | None:
    """Why the expectations do not add up to the task's ``points``, or ``None`` (also if none has points).

    The one sum check: the Abhakeliste (`checklist_problem`) and the editor (`expectation_draft`) use it.

    Args:
        name: Task code to name in the message (empty where the task is obvious).
    """
    full = full_points(expectations)
    if full is None or points is None or abs(full - points) <= _EPSILON:
        return None
    return f"Die Erwartungen{f' von {name}' if name else ''} ergeben {points_text(full)} P, die Aufgabe hat {points_text(points)} P"


def checklist_problem(task: CatalogTask, max_points: float) -> str | None:
    """Why the Abhakeliste cannot score ``task`` with ``max_points`` in this exam, or ``None`` if it can."""
    if task.points is None:
        return f"Die Blattwerk-Klausur nennt für {task.code} keine Punkte."
    if full_points(task.expectations) is None:
        return f"Für {task.code} gibt es keine Erwartungen mit Punkten."
    problem = sum_problem(task.expectations, task.points, task.code)
    if problem is not None:
        return f"{problem} – bitte mit „Bearbeiten…“ angleichen."
    if abs(Decimal(str(max_points)) - task.points) > _EPSILON:
        return f"{task.code} hat in dieser Klausur {points_text(max_points)} P, in Blattwerk {points_text(task.points)} P."
    return None
