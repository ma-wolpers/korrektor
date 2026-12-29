"""The pen of the correction view: one stroke from press to release is one mark.

While the button is held, the stroke is a plain canvas line in the mark's colour and width; at
the release it becomes a mark like any other (`mark_ink.drawn_stroke`) and one undo step.

Writing starts new strokes on and beside old ones all the time. So the pen differs from the other
tools in two ways: dragging always draws, also on a mark - only a click without a way selects it,
and then it can be moved as usual. And a finished stroke is not selected, else its grips would
be in the way of the next one.
"""

from __future__ import annotations

import math

from korrektor.adapters.gui.mark_gesture import DrawInk, Point
from korrektor.core.domain.annotation_move import clamp_into_box
from korrektor.core.domain.mark_geometry import symbol_em_pt
from korrektor.core.domain.mark_ink import drawn_stroke
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.infrastructure.rendering.mark_shapes import stroke_width

from bw_gui.runtime import ui

CLICK_WAY_PX = 5.0
"""A shorter way on a mark is a click that selects it."""


class MainWindowCorrectionInkMixin:
    """Draw freehand strokes on the correction canvas."""

    def _pen_draws_over(self, mark_id: str) -> bool:
        """True if a press on this mark starts a stroke instead of grabbing the mark (see the module docstring)."""
        pen = self._mark_tool().kind is MarkKind.INK and not self._correction_in_results_step()
        return pen and mark_id not in self._mark_selection.ids

    def _begin_ink(self, canvas_x: float, canvas_y: float, over: str | None) -> None:
        """Set the pen down; beside every region nothing happens.

        Args:
            canvas_x: Place on the canvas.
            canvas_y: Place on the canvas.
            over: The mark that lies there, if any.
        """
        mark = self._new_annotation_at(canvas_x, canvas_y, MarkKind.INK, "")
        if mark is None:
            return
        self._mark_gesture = DrawInk(
            mark=mark, segment=self._segment_for_annotation(mark), start=(canvas_x, canvas_y), points_pt=[(mark.x, mark.y)], over=over
        )
        self._status_var.set("Freihand: mit gedrückter Maustaste zeichnen, ein Klick auf eine Markierung wählt sie aus")

    def _continue_ink(self, gesture: DrawInk, pointer: Point) -> None:
        """The pen moved: add the place, inside the region, and lengthen the line on the canvas."""
        gesture.way_px = max(gesture.way_px, math.dist(gesture.start, pointer))
        place = clamp_into_box(*self._canvas_to_pdf_coords(*pointer, gesture.segment), gesture.segment.clip_box)
        if place == gesture.points_pt[-1]:
            return
        gesture.points_pt.append(place)
        line = [value for point in gesture.points_pt for value in self._pdf_to_canvas_coords(*point, gesture.segment)]
        if gesture.item is None:
            width = stroke_width(symbol_em_pt(None, gesture.mark.font_size) * gesture.segment.scale)
            gesture.item = self._correction_canvas.create_line(
                *line, fill=gesture.mark.color_hex, width=width, capstyle=ui.ROUND, joinstyle=ui.ROUND
            )
        else:
            self._correction_canvas.coords(gesture.item, *line)

    def _end_ink(self, gesture: DrawInk, *, lost: bool) -> None:
        """Lift the pen: save the stroke, or select the mark that was merely clicked.

        Args:
            gesture: The stroke.
            lost: The window lost the mouse. A stroke is kept as far as it got, a mere press sets nothing.
        """
        if gesture.item is not None:
            self._correction_canvas.delete(gesture.item)
        if gesture.way_px < CLICK_WAY_PX and (lost or gesture.over is not None):
            if gesture.over is not None and not lost:
                self._mark_selection.select(gesture.over)
                self._render_correction_annotations()
            return
        (gesture.mark.x, gesture.mark.y), gesture.mark.geometry = drawn_stroke(gesture.points_pt)
        if self._place_annotation(gesture.mark, select=False):
            self._status_var.set("Markierung gesetzt: Freihand")
