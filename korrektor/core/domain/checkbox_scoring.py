"""Ankreuzfelder: what the printed check boxes are, and how the crosses on them score a (sub)task (pure).

The source measures every check box when it exports the exam and hands them over
in the layout (`print_layout.PrintLayout.answer_fields`, raw); `answer_fields_of`
turns them into `AnswerField` values. Reading the scans (`infrastructure/imaging/
checkbox_detection`) says per box `CHECKED`, `EMPTY` or `UNCLEAR`; `code_points`
turns the boxes of one code into points by the code's ``scoring`` (catalog,
`CatalogTask.scoring`). The formula lives only here (Blattwerk knows only the key and
its label).

Formula (user decision 2026-12-30): one share = the points of the (sub)task ÷ the
number of its correct boxes.

* ``per_box`` ("je richtiges Kreuz"): every ticked correct box gives one share.
* ``per_box_penalty`` ("ein falsches zieht ab", the default): as ``per_box``, and every
  ticked wrong box takes one share off; never below 0.
* ``all_or_nothing`` ("alles oder nichts"): full points only if exactly the correct
  boxes are ticked, else 0.

Points are rounded to the hundredth the score file keeps (half up), never above the
maximum. Any `UNCLEAR` box of the code means no points at all: an unclear box is
never guessed, the teacher looks (`code_points` returns ``None``).

The box of the part choice ("Diesen Wahlteil wähle ich.", kind `KIND_CHOICE`) has no
code and no correct answer; reading it only says which part was chosen.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from korrektor.core.domain.model_regions import RegionBox
from korrektor.core.domain.print_layout import LayoutError, PrintLayout

CHECKED = "checked"
EMPTY = "empty"
UNCLEAR = "unclear"
BOX_STATES = (CHECKED, EMPTY, UNCLEAR)

KIND_CHOICE = "choice"

ALL_OR_NOTHING = "all_or_nothing"
PER_BOX = "per_box"
PER_BOX_PENALTY = "per_box_penalty"
SCORINGS = (ALL_OR_NOTHING, PER_BOX, PER_BOX_PENALTY)
DEFAULT_SCORING = PER_BOX_PENALTY
"""Blattwerk's default too; the manifest names the effective key, this only stands in for an older catalog without one."""

_HUNDREDTH = Decimal("0.01")

FieldKey = tuple[int, int, int]
"""``(block, group, option)``: one box, unique within an exam."""


@dataclass(frozen=True, slots=True)
class AnswerField:
    """One printed check box: its (sub)task, where it sits and whether ticking it is right.

    Attributes:
        kind: ``mc``, ``checkgrid`` or `KIND_CHOICE`.
        code: The (sub)task (catalog code, upper case); ``None`` for the part choice.
        part: The exam part a choice box chooses (``"B"``); ``None`` for every other box.
        block, group, option: Identity of the box (question/row and box/column within the block).
        correct: Ticking it is right; ``None`` for the part choice.
        page: Page of the printed exam (from 1), not yet the exam page (white pages, `template_alignment.places_of`).
        box: The box's character cell in points, top left origin.
    """

    kind: str
    code: str | None
    part: str | None
    block: int
    group: int
    option: int
    correct: bool | None
    page: int
    box: RegionBox

    @property
    def key(self) -> FieldKey:
        """``(block, group, option)``."""
        return (self.block, self.group, self.option)


def answer_fields_of(layout: PrintLayout | None) -> tuple[AnswerField, ...]:
    """The check boxes of a usable layout, in print order; ``()`` without layout or with an unusable one.

    Raises:
        LayoutError: An entry is broken (the layout came damaged from the source; re-reading it is the remedy).
    """
    if layout is None or not layout.is_usable:
        return ()
    try:
        return tuple(_field(raw, len(layout.pages)) for raw in layout.answer_fields)
    except (KeyError, TypeError, ValueError) as exc:
        raise LayoutError(f"Die Lage der Ankreuzkästchen ist beschädigt ({exc}).") from exc


def fields_by_code(fields: Sequence[AnswerField]) -> dict[str, tuple[AnswerField, ...]]:
    """The boxes of every code, in print order (part choice boxes left out)."""
    grouped: dict[str, list[AnswerField]] = {}
    for item in fields:
        if item.code is not None:
            grouped.setdefault(item.code, []).append(item)
    return {code: tuple(items) for code, items in grouped.items()}


def scoring_key(raw: str | None) -> str | None:
    """The scoring of a catalog entry: its key, `DEFAULT_SCORING` without one, ``None`` for an unknown key (code is not read)."""
    if raw is None:
        return DEFAULT_SCORING
    return raw if raw in SCORINGS else None


def code_points(scoring: str, max_points: Decimal, fields: Sequence[AnswerField], states: Mapping[FieldKey, str]) -> Decimal | None:
    """Points of one code from the states of its boxes (formula in the module docstring).

    Args:
        scoring: One of `SCORINGS`.
        max_points: The (sub)task's points in this exam.
        fields: Every box of the code (`fields_by_code`).
        states: State of every box (`BOX_STATES`); a missing box counts as `UNCLEAR`.

    Returns:
        The points, or ``None`` when a box is unclear or the code has no correct box (nothing to score by).

    Raises:
        ValueError: ``scoring`` is no known key (callers check with `scoring_key` first).
    """
    if scoring not in SCORINGS:
        raise ValueError(f"unknown scoring: {scoring!r}")
    seen = [states.get(item.key, UNCLEAR) for item in fields]
    correct = [item for item in fields if item.correct]
    if UNCLEAR in seen or not correct:
        return None
    ticked = {item.key for item, state in zip(fields, seen) if state == CHECKED}
    right = sum(1 for item in correct if item.key in ticked)
    if scoring == ALL_OR_NOTHING:
        return max_points if ticked == {item.key for item in correct} else Decimal(0)
    wrong = len(ticked) - right if scoring == PER_BOX_PENALTY else 0
    raw = max_points * (right - wrong) / len(correct)
    return min(max(raw, Decimal(0)), max_points).quantize(_HUNDREDTH, rounding=ROUND_HALF_UP)


def _field(raw: Mapping[str, Any], page_count: int) -> AnswerField:
    """One entry of ``answer_fields``; its page must exist and its box must have an area."""
    x0, y0, x1, y1 = (float(value) for value in raw["box"])
    page = int(raw["page"])
    if not 1 <= page <= page_count or x1 <= x0 or y1 <= y0:
        raise ValueError(f"Kästchen auf Seite {page} liegt nicht auf einer Seite")
    code = raw.get("code")
    correct = raw.get("correct")
    return AnswerField(
        kind=str(raw["kind"]),
        code=str(code).strip().upper() if code else None,
        part=str(raw["part"]) if raw.get("part") else None,
        block=int(raw["block"]),
        group=int(raw["group"]),
        option=int(raw["option"]),
        correct=bool(correct) if correct is not None else None,
        page=page,
        box=RegionBox(x0, y0, x1, y1),
    )
