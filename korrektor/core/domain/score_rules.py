"""Rules for a single score entry, checked before anything is written.

``points_error`` is the one check every score save goes through
(``UiIntentControllerScoringMixin.save_score_immediate``): points must not be negative
and must not exceed the task's own maximum. Bonus tasks have their own maximum too
(``2c:2?`` allows at most 2 points); only their effect on the exam total differs.

``step_error`` checks typed points against the user's smallest point step
(`stammbuch.point_step`, user decision 2026-12-30); the full points always fit. The
caller decides when it applies (only to a changed value, never to points read or ticked).
"""

from __future__ import annotations

from decimal import Decimal

from stammbuch.point_step import fits_task, step_text

from korrektor.core.domain.grading_catalog import points_text

_TOLERANCE = 1e-9


def points_error(points: float, max_points: float, task_code: str) -> str | None:
    """Why ``points`` cannot be saved for ``task_code``, or ``None`` if they can.

    Examples:
        >>> points_error(4.0, 4.0, "2A") is None
        True
        >>> points_error(5.0, 4.0, "2A")
        '5 Punkte sind mehr als die 4 möglichen Punkte von Aufgabe 2A.'
    """
    if points < 0:
        return "Punkte dürfen nicht negativ sein."
    if points > max_points + _TOLERANCE:
        return f"{points:g} Punkte sind mehr als die {max_points:g} möglichen Punkte von Aufgabe {task_code}."
    return None


def step_error(points: float, step: Decimal, max_points: float, task_code: str) -> str | None:
    """Why ``points`` do not fit the smallest point step, or ``None`` if they do (full points always fit).

    Examples:
        >>> step_error(1.5, Decimal("0.5"), 4.0, "2A") is None
        True
        >>> step_error(0.75, Decimal("0.5"), 4.0, "2A")
        '0,75 P geht nicht: Punkte gehen in Schritten von 0,5 P (Aufgabe 2A). Den Schritt stellst du unter Einstellungen → Bewertung ein.'
    """
    if fits_task(points, step, max_points):
        return None
    return (
        f"{points_text(points)} P geht nicht: Punkte gehen in Schritten von {step_text(step)} P (Aufgabe {task_code}). "
        "Den Schritt stellst du unter Einstellungen → Bewertung ein."
    )
