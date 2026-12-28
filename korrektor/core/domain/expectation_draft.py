"""Draft of the expectation editor: typed rows -> checked expectations and their sum (pure, no GUI).

The window holds one `DraftRow` per line, everything as typed. `check_rows`
turns them into the wanted list for Blattwerk (`blattwerk_edit_contract`) and
says what is still wrong, so "Speichern" can be locked with the reason beside
it. The sum uses the Abhakeliste's own rule (`expectation_scoring`).
Blattwerk checks everything again when saving and has the last word.

**Sum rule** (user decision): saving needs the expectations to give exactly
the task's points. Not checked if no expectation has points at all, as in
Blattwerk. It *is* checked with notes without points in between, where
Blattwerk only warns (SL006).

GRENZE: rows cannot be reordered; new ones stand behind the existing ones.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from korrektor.core.domain.blattwerk_catalog import parse_points_text, points_text
from korrektor.core.domain.blattwerk_edit_contract import EditItem, RawExpectation
from korrektor.core.domain.expectation_horizon import DEDUCTIONS, OPTIONS, PATH, SHARED, role_of
from korrektor.core.domain.expectation_scoring import full_points, sum_problem


@dataclass(frozen=True, slots=True)
class DraftRow:
    """One line of the editor as typed.

    ``points`` is the typed text, without sign for a deduction. ``role`` and
    ``path`` say how it counts (`expectation_horizon` roles). ``index`` is the
    expectation's current position, ``None`` = new.
    """

    text: str = ""
    points: str = ""
    role: str = SHARED
    path: str | None = None
    kind: str | None = None
    index: int | None = None


@dataclass(frozen=True, slots=True)
class DraftCheck:
    """Result of `check_rows`: the wanted list (only valid without ``problem``), the sum and what is wrong.

    ``total``: what all expectations together give, ``None`` = none has points
    or a row is not readable. ``row``: position of the row ``problem`` is about.
    """

    items: tuple[EditItem, ...]
    total: Decimal | None
    problem: str | None = None
    row: int | None = None


def rows_of(entries: Sequence[RawExpectation]) -> list[DraftRow]:
    """The editor rows for the expectations of one target."""
    rows = []
    for index, raw in enumerate(entries):
        role = role_of(raw.as_expectation(index))
        points = "" if raw.points is None else points_text(abs(raw.points))
        rows.append(DraftRow(raw.text, points, role, raw.path if role == PATH else None, raw.kind, index))
    return rows


def cap_text_of(entries: Sequence[RawExpectation]) -> str:
    """The shared maximum of the options as text ("" without options; Blattwerk allows only one per task)."""
    return next((points_text(raw.cap) for raw in entries if raw.cap is not None), "")


def path_letters(rows: Sequence[DraftRow]) -> list[str]:
    """The ways to choose from: a and b, every used one and the next free one."""
    used = [ord(row.path) - ord("a") for row in rows if row.path]
    return [chr(ord("a") + number) for number in range(min(26, max([1, *(number + 1 for number in used)]) + 1))]


def check_rows(rows: Sequence[DraftRow], cap_text: str, task_points: Decimal | None, entries: Sequence[RawExpectation]) -> DraftCheck:
    """Check the typed rows of one task and build the wanted list.

    Args:
        rows: The editor's lines in order.
        cap_text: Typed shared maximum of the options (ignored without options).
        task_points: The task's points in the `.kbw`.
        entries: The current expectations (`EditView.targets`), for values the editor does not show.
    """
    cap = None
    if any(row.role == OPTIONS for row in rows):
        cap = _points(cap_text)
        if cap is None or cap <= 0:
            return DraftCheck((), None, "Für die Auswahl fehlt der gemeinsame Höchstwert.")
    items = []
    for position, row in enumerate(rows):
        problem = _row_problem(row)
        if problem is not None:
            return DraftCheck((), None, problem, position)
        previous = entries[row.index] if row.index is not None else None
        items.append(EditItem(row.index, _raw(row, cap, previous)))
    expectations = [item.raw.as_expectation(position) for position, item in enumerate(items)]
    return DraftCheck(tuple(items), full_points(expectations), sum_problem(expectations, task_points))


def check_notes(rows: Sequence[DraftRow], entries: Sequence[RawExpectation]) -> DraftCheck:
    """Check the task-level notes: only their text can be edited, other values stay as they are."""
    items = []
    for position, row in enumerate(rows):
        if not row.text.strip():
            return DraftCheck((), None, _NO_TEXT, position)
        previous = entries[row.index] if row.index is not None else RawExpectation("")
        items.append(EditItem(row.index, RawExpectation(row.text.strip(), previous.points, previous.path, previous.cap, previous.kind)))
    return DraftCheck(tuple(items), None)


def is_changed(items: Sequence[EditItem], entries: Sequence[RawExpectation]) -> bool:
    """Whether the wanted list differs from the current expectations."""
    return [item.raw for item in items] != list(entries) or any(item.index != position for position, item in enumerate(items))


_NO_TEXT = "Hier fehlt der Text (oder die Zeile mit × entfernen)."


def _row_problem(row: DraftRow) -> str | None:
    """What is wrong with one row on its own, or ``None``."""
    if not row.text.strip():
        return _NO_TEXT
    points = _points(row.points)
    if points is None and row.points.strip():
        return f"„{row.points.strip()}“ ist keine Punktzahl."
    if points is None and (row.role != SHARED or row.kind is not None):
        return "Hier fehlen die Punkte. Ein Hinweis ohne Punkte zählt „immer“ und hat keine Art."
    if points is not None and points < 0:
        return "Bitte ohne Minus eintragen und bei „Zählt“ den Abzug wählen."
    if points == 0 and row.role == DEDUCTIONS:
        return "Ein Abzug braucht mehr als 0 Punkte."
    return None


def _raw(row: DraftRow, cap: Decimal | None, previous: RawExpectation | None) -> RawExpectation:
    """The expectation a checked row stands for.

    A deduction may carry a way letter that has no effect in Blattwerk; it is
    not shown and therefore kept, not dropped silently.
    """
    points = _points(row.points)
    path = row.path if row.role == PATH else None
    if row.role == DEDUCTIONS:
        points = -points
        if previous is not None and previous.points is not None and previous.points < 0:
            path = previous.path
    return RawExpectation(row.text.strip(), points, path, cap if row.role == OPTIONS else None, row.kind)


def _points(text: str) -> Decimal | None:
    """`parse_points_text`, with ``None`` for an empty *or* unreadable text."""
    try:
        return parse_points_text(text)
    except ValueError:
        return None
