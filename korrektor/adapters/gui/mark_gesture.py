"""What the held mouse button is doing with a mark on the correction canvas (data only).

One object per gesture, kept in ``_mark_gesture`` from press to release
(`MainWindowCorrectionGesturesMixin`); ``None`` means that nothing is going on.
"""

from __future__ import annotations

from dataclasses import dataclass

from korrektor.adapters.gui.main_window_types import CorrectionSegment
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.oriented_box import Grip, OrientedBox

Point = tuple[float, float]


@dataclass(slots=True, kw_only=True)
class MarkGesture:
    """A mark is being changed with the mouse.

    ``before_payload`` is the exam at the press. It must not be taken later: at the release the
    exam already holds the new state, and undo would do nothing. ``description`` names the undo
    step, ``changed`` says whether there is anything to save.
    """

    annotation_id: str
    segment: CorrectionSegment
    before_payload: dict[str, object]
    description: str
    changed: bool = False


@dataclass(slots=True, kw_only=True)
class MoveMark(MarkGesture):
    """A mark follows the pointer.

    ``grab_offset`` is the mark's anchor minus the pointer in PDF points; ``alone`` (Alt) leaves
    the other members of its sync group where they are.
    """

    grab_offset: Point
    alone: bool


@dataclass(slots=True, kw_only=True)
class TransformMark(MarkGesture):
    """A grip is being dragged: larger, longer, turned.

    ``box`` (canvas pixels) and ``font_size`` are those at the grab at ``grab``; every step is
    computed from them, never from the step before.

    A new line or shape is drawn the same way, with a grip of a ``box`` that has no extent yet.
    ``pending`` is then the mark that is not on the page until the pointer has really moved; a
    mere click sets it as it is, in its standard size.
    """

    grip: Grip
    grab: Point
    box: OrientedBox
    font_size: float
    pending: PdfAnnotation | None = None
