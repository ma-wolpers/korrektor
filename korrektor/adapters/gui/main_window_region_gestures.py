"""Mouse on the Zuschnitt page: draw a new frame, or pick up an existing one by its band (click or move).

One press, one decision (`MainWindowRegionGesturesMixin._on_canvas_press`):

* on the 1 cm band of a frame: it is selected; dragging moves it, a mere
  click puts the cursor into its task field.
* with Alt, or while "Bereich neu ziehen" is armed, also on a band: a new
  frame is drawn (Alt is the exception to the normal drag as in the Korrektur).
* anywhere else: a new frame is drawn.

GRENZE: where the bands of two frames overlap, the one drawn on top is picked up.
"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from korrektor.adapters.gui.main_window_types import DraftRegion
from korrektor.core.domain.annotation_move import clamp_into_box

MIN_DRAG_PX = 5  # shorter drags are a click: nothing is drawn or moved

Point = tuple[float, float]


@dataclass(slots=True)
class DrawGesture:
    """A new frame is being drawn: where it began and its rubber band on the canvas."""

    start: Point
    rubber_band: int


@dataclass(slots=True)
class MoveGesture:
    """A frame was picked up: which one, its box before (PDF points) and how far it is shifted (canvas pixels)."""

    start: Point
    item_id: str
    tag: str
    page_number: int
    box: tuple[float, float, float, float]
    shift: Point = (0.0, 0.0)
    moving: bool = False


class MainWindowRegionGesturesMixin:
    """Press, drag, release and cancel on the Zuschnitt canvas (bw-gui ``bind_drag``), both steps.

    While moving, only the canvas items follow the mouse; the frame is placed
    once on release (`_place_region`: one save, one undo step). The task field
    gets the focus on release, never on press: ``bind_drag`` ends a drag when
    the window reports a focus change.
    """

    def _canvas_point(self, event) -> Point:
        """Mouse position in canvas coordinates (scrolled)."""
        return float(self._reading_canvas.canvasx(event.x)), float(self._reading_canvas.canvasy(event.y))

    def _frame_at(self, x: float, y: float) -> str | None:
        """Tag (``region:<id>``/``draft:<id>``) of the topmost frame whose band or outline is at ``(x, y)``."""
        canvas = self._reading_canvas
        for item in reversed(canvas.find_overlapping(x - 1, y - 1, x + 1, y + 1)):
            tags = canvas.gettags(item)
            if "region" in tags:
                return next(tag for tag in tags if tag.startswith(("region:", "draft:")))
        return None

    def _on_canvas_press(self, event) -> None:
        """Decide between drawing and picking up (module docstring); picking up another frame saves the current one first."""
        self._on_canvas_drag_cancel(None)
        if self._zuschnitt_step() is None:
            return
        x, y = self._canvas_point(event)
        draws = self._event_has_alt_modifier(event) or self._redraw_target_region_id is not None
        tag = None if draws else self._frame_at(x, y)
        if tag is None:
            self._region_gesture = DrawGesture((x, y), self._reading_canvas.create_rectangle(x, y, x, y, outline="#1f6feb", width=2))
            return
        item_id = tag.split(":", 1)[1]
        if item_id != self._selected_region_id:
            if not self._commit_reading_fields_if_possible():
                return
            self._select_region_by_id(item_id)
        place = self._place_of(item_id)
        if place is not None:
            _student_pdf, page_number, box = place
            self._region_gesture = MoveGesture((x, y), item_id, tag, page_number, box)

    def _on_canvas_drag(self, event) -> None:
        """Stretch the rubber band, or shift the picked-up frame (it stays on the page)."""
        gesture = self._region_gesture
        if gesture is None:
            return
        x, y = self._canvas_point(event)
        if isinstance(gesture, DrawGesture):
            self._reading_canvas.coords(gesture.rubber_band, *gesture.start, x, y)
            return
        dx, dy = x - gesture.start[0], y - gesture.start[1]
        if not gesture.moving and max(abs(dx), abs(dy)) < MIN_DRAG_PX:
            return
        gesture.moving = True
        before, gesture.shift = gesture.shift, self._shift_on_page(gesture.box, dx, dy)
        self._reading_canvas.move(gesture.tag, gesture.shift[0] - before[0], gesture.shift[1] - before[1])

    def _shift_on_page(self, box: tuple[float, float, float, float], dx: float, dy: float) -> Point:
        """``(dx, dy)`` canvas pixels, shortened so that ``box`` does not leave the shown page."""
        x0, y0, x1, y1 = self._box_to_canvas(box)
        room = (0.0, 0.0, max(0.0, self._render_photo.width() - (x1 - x0)), max(0.0, self._render_photo.height() - (y1 - y0)))
        left, top = clamp_into_box(x0 + dx, y0 + dy, room)
        return left - x0, top - y0

    def _keep_move_after_redraw(self) -> None:
        """Frames were drawn anew at their saved places: shift the one being moved again (end of `_redraw_region_frames`)."""
        if isinstance(self._region_gesture, MoveGesture):
            self._reading_canvas.move(self._region_gesture.tag, *self._region_gesture.shift)

    def _on_canvas_drag_cancel(self, _reason) -> None:
        """Drag aborted (window lost focus, or its release never came): nothing is drawn, a moved frame returns."""
        gesture, self._region_gesture = self._region_gesture, None
        if isinstance(gesture, DrawGesture):
            self._reading_canvas.delete(gesture.rubber_band)
        elif gesture is not None and gesture.moving:
            self._redraw_region_frames()

    def _on_canvas_release(self, event) -> None:
        """Finish the drag: a drawn box becomes a frame, a moved frame is placed, a click focuses the task field."""
        self._on_canvas_drag(event)
        gesture, self._region_gesture = self._region_gesture, None
        if isinstance(gesture, DrawGesture):
            x0, y0, x1, y1 = self._reading_canvas.coords(gesture.rubber_band)
            self._reading_canvas.delete(gesture.rubber_band)
            if min(x1 - x0, y1 - y0) >= MIN_DRAG_PX:
                self._finish_drawn_box(self._canvas_box_to_pdf(x0, y0, x1, y1))
        elif gesture is not None and gesture.moving:
            self._finish_move(gesture)
        elif gesture is not None:
            self._focus_reading_task_input()

    def _canvas_box_to_pdf(self, x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
        """Canvas pixels of the shown page as a box in PDF points (inverse of `_box_to_canvas`)."""
        return x0 * self._x_factor, y0 * self._y_factor, x1 * self._x_factor, y1 * self._y_factor

    def _finish_move(self, gesture: MoveGesture) -> None:
        """Place the moved frame; refused or declined, it returns to where it was."""
        context = self._current_canvas_context()
        x0, y0, x1, y1 = gesture.box
        dx, dy = gesture.shift[0] * self._x_factor, gesture.shift[1] * self._y_factor
        moved = context is not None and self._place_region(
            gesture.item_id,
            student_pdf=context[0].pdf_filename,
            page_number=gesture.page_number,
            box=(x0 + dx, y0 + dy, x1 + dx, y1 + dy),
            action="verschoben",
        )
        if not moved:
            self._redraw_region_frames()

    def _finish_drawn_box(self, box: tuple[float, float, float, float]) -> None:
        """Use the drawn ``box`` for an armed "Bereich neu ziehen", else as a new draft whose tasks can be typed at once.

        The frame selected so far is saved first. If its input is rejected, the
        new frame is dropped and the cursor stays in the field, so there is
        one thing to correct and never a second message.
        """
        context = self._current_canvas_context()
        if context is None:
            return
        student, page_number = context
        if self._try_apply_pending_redraw(student_pdf=student.pdf_filename, page_number=page_number, box=box):
            return
        if not self._commit_reading_fields_if_possible():
            return
        draft = DraftRegion(
            draft_id=f"draft-{uuid4().hex[:10]}",
            student_pdf=student.pdf_filename if self._extra_mode_active else "",
            page_number=page_number,
            box=box,
            area_codes=[self._next_area_label()],
        )
        self._change_draft(draft, draft.place, "Bereich gezogen")
        self._refresh_region_editor()
        self._select_region_by_id(draft.draft_id)
        self._status_var.set("Bereich markiert. Aufgaben eintragen – gespeichert wird beim Verlassen des Feldes.")
        self._focus_reading_task_input()
