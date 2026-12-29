"""What the held mouse button is doing on the correction canvas (data only).

One object per gesture, kept in ``_mark_gesture`` from press to release
(`MainWindowCorrectionGesturesMixin`); ``None`` means that nothing is going on.
A `MarkGesture` changes marks of the exam: `MoveMark`, `MoveMarks`, `TransformMark`. `DrawInk`
makes a new mark, `SelectArea` changes only what is selected.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from korrektor.adapters.gui.main_window_types import CorrectionSegment
from korrektor.core.domain.mark_geometry import MarkGeometry
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.oriented_box import Grip, OrientedBox

Point = tuple[float, float]

CLICK_WAY_PX = 5.0
"""A shorter way of the pointer is a click where dragging and clicking mean different things."""


@dataclass(slots=True, kw_only=True)
class MarkGesture:
    """Marks are being changed with the mouse.

    ``before_payload`` is the exam at the press. It must not be taken later: at the release the
    exam already holds the new state, and undo would do nothing. ``description`` names the undo
    step, ``grab`` is the place of the press on the canvas, ``changed`` says whether there is
    anything to save.

    ``pending`` are new marks, a line being drawn or copies made with Ctrl. They join the exam only
    when the pointer has really moved (`CLICK_WAY_PX`), so a mere click never leaves a tiny line or
    a copy that nobody sees.
    """

    before_payload: dict[str, object]
    description: str
    grab: Point
    pending: list[PdfAnnotation] = field(default_factory=list)
    changed: bool = False


@dataclass(slots=True, kw_only=True)
class MoveMark(MarkGesture):
    """One mark follows the pointer, also into another Bereich.

    ``grab_offset`` is the mark's anchor minus the pointer in PDF points; ``alone`` (Alt) leaves
    the other members of its sync group where they are.
    """

    annotation_id: str
    segment: CorrectionSegment
    grab_offset: Point
    alone: bool


@dataclass(slots=True, frozen=True, kw_only=True)
class MovedMark:
    """One of several marks that move together: where it started, and its sync group with their places."""

    mark: PdfAnnotation
    start: Point
    segment: CorrectionSegment
    followers: list[tuple[PdfAnnotation, Point]]


@dataclass(slots=True, kw_only=True)
class MoveMarks(MarkGesture):
    """All selected marks move together, each inside its own Bereich.

    ``clicked`` is the mark under the pointer; without a movement it alone gets selected.
    """

    marks: list[MovedMark]
    clicked: str
    alone: bool


@dataclass(slots=True, kw_only=True)
class TransformMark(MarkGesture):
    """A grip is being dragged: larger, longer, turned.

    ``box`` (canvas pixels), ``font_size`` and ``geometry`` are those at the grab at ``grab``; every
    step is computed from them, never from the step before.

    A new line or shape is drawn the same way, with a grip of a ``box`` that has no extent yet
    and the mark in ``pending``; a mere click sets it as it is, in its standard size.
    """

    annotation_id: str
    segment: CorrectionSegment
    grip: Grip
    box: OrientedBox
    font_size: float
    geometry: MarkGeometry | None


@dataclass(slots=True, kw_only=True)
class DrawInk:
    """A freehand stroke is being drawn; nothing of it is in the exam before the release.

    ``mark`` is the mark it will become, still without its path; ``points_pt`` are the places so
    far on the page, ``item`` the line that shows them on the canvas. ``way_px`` is how far the
    pointer has been from ``start`` (canvas) at most, ``over`` the mark that lay under the press.
    """

    mark: PdfAnnotation
    segment: CorrectionSegment
    start: Point
    points_pt: list[Point]
    over: str | None = None
    way_px: float = 0.0
    item: int | None = None


@dataclass(slots=True, frozen=True, kw_only=True)
class SelectArea:
    """A selection rectangle is being pulled up from ``start`` (canvas); ``before`` was selected already and stays so."""

    start: Point
    before: tuple[str, ...]
