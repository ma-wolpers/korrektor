"""Display formatting of evaluation values - one place for "unscored" vs. "0" and for task labels.

Unscored (``None``) is always shown as an en dash, a real 0 as "0", a task whose page is
missing in the scan as "entfällt", so the three can never be confused in any view of the
"Auswertung" window or on the Feedbackseite. `task_label` is the one task label
of the GUI (Zuschnitt checklist, Korrektur dropdown, Auswertung), so a bonus task is
marked the same way everywhere. No computation happens here.
"""

from __future__ import annotations

from korrektor.core.domain.report_sections import ABSENT_TEXT

UNSCORED = "–"


def number(value: float | None, *, is_absent: bool = False) -> str:
    """``None`` -> "–" ("entfällt" if absent), otherwise the compact number (``2``, ``1.5``)."""
    if is_absent:
        return ABSENT_TEXT
    return UNSCORED if value is None else f"{value:g}"


def points(achieved: float | None, max_points: float, *, is_absent: bool = False) -> str:
    """"1.5 / 2", "– / 2" while unscored, "entfällt" if absent."""
    return ABSENT_TEXT if is_absent else f"{number(achieved)} / {max_points:g}"


def task_points(achieved: float | None, max_points: float, is_bonus: bool, *, is_absent: bool = False) -> str:
    """`points` of one task, marked "(Bonus)" for a bonus task: "1 / 2 (Bonus)"."""
    return points(achieved, max_points, is_absent=is_absent) + (" (Bonus)" if is_bonus and not is_absent else "")


def percent(value: float | None) -> str:
    """"75 %" (rounded), or "–"."""
    return UNSCORED if value is None else f"{value:.0f} %"


def task_label(code: str, max_points: float, is_bonus: bool, *, compact: bool = False) -> str:
    """"2C (2 P.)" / "2C (2 P., Bonus)"; ``compact`` for column headers: "2C (2)" / "2C (+2)"."""
    if compact:
        return f"{code} ({'+' if is_bonus else ''}{max_points:g})"
    return f"{code} ({max_points:g} P.{', Bonus' if is_bonus else ''})"


def count_of(count: int, total: int) -> str:
    """"3/5"."""
    return f"{count}/{total}"
