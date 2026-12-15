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
display number (`expectation_horizon`).
"""

from __future__ import annotations

from collections.abc import Iterable
from decimal import Decimal

from app.core.domain.blattwerk_catalog import CatalogTask, Expectation, points_text
from app.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, role_of

_EPSILON = Decimal("0.000001")


def raw_total(expectations: Iterable[Expectation], ticked: Iterable[int]) -> Decimal:
    """Points of the ticked expectations by the scoring rule, not yet clamped (may be negative)."""
    chosen = set(ticked)
    shared = options = deductions = Decimal(0)
    paths: dict[str, Decimal] = {}
    caps: list[Decimal] = []
    for item in expectations:
        role = role_of(item)
        if role == OPTIONS and item.cap is not None:
            caps.append(item.cap)
        if item.index not in chosen or item.points is None:
            continue
        if role == DEDUCTIONS:
            deductions += -abs(item.points)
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


def checklist_problem(task: CatalogTask, max_points: float) -> str | None:
    """Why the Abhakeliste cannot score ``task`` with ``max_points`` in this exam, or ``None`` if it can."""
    if task.points is None:
        return f"Die Blattwerk-Klausur nennt für {task.code} keine Punkte."
    positive = [item.index for item in task.expectations if item.points is not None and role_of(item) != DEDUCTIONS]
    if not positive:
        return f"Für {task.code} gibt es keine Erwartungen mit Punkten."
    full = raw_total(task.expectations, positive)
    if abs(full - task.points) > _EPSILON:
        return (
            f"Die Erwartungen von {task.code} ergeben {points_text(full)} P, die Aufgabe hat {points_text(task.points)} P "
            "– bitte in Blattwerk angleichen."
        )
    if abs(Decimal(str(max_points)) - task.points) > _EPSILON:
        return f"{task.code} hat in dieser Klausur {points_text(max_points)} P, in Blattwerk {points_text(task.points)} P."
    return None
