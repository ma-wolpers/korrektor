"""Mouse on the correction canvas: press, drag, release (bw-gui ``bind_drag``).

One press, one decision (`_on_correction_canvas_press`). What the press began is one
`MarkGesture` object in ``_mark_gesture``; ``None`` means that no button is held. The exam
object is changed live while dragging, but saved only once on release, so one gesture is one
undo step.
"""

from __future__ import annotations

from korrektor.adapters.gui.mark_gesture import DrawInk, MoveMark, Point, TransformMark
from korrektor.core.domain.annotation_move import move_annotations
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import Resize
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts import KeyModifiers
from bw_gui.contracts.events import EventResult

_DRAWING_HINTS = {
    Resize.LENGTH: "bis ans Ende ziehen (Umschalt: ohne Einrasten)",
    Resize.BOX: "bis zur gegenüberliegenden Ecke ziehen",
}


class MainWindowCorrectionGesturesMixin:
    """Select, place and drag marks on the correction canvas."""

    @staticmethod
    def _event_has_alt_modifier(event) -> bool:
        """Alt held when the drag started (bw-gui modifier contract; unknown state -> no).

        Formerly a raw ``event.state`` mask that also treated 0x0008 as Alt - on win32
        that bit is NumLock, so with NumLock on every drag detached the mark from its
        sync group.
        """
        modifiers = event.start_modifiers
        return isinstance(modifiers, KeyModifiers) and modifiers.alt

    def _correction_canvas_point(self, event) -> Point:
        """Mouse position in coordinates of the scrolled correction canvas."""
        return float(self._correction_canvas.canvasx(event.x)), float(self._correction_canvas.canvasy(event.y))

    def _on_correction_canvas_press(self, event):
        """Handle a press on the correction canvas (``DragEvent``).

        Supersymbol preview: apply it. Otherwise the first that applies: a
        grip of the selected mark (`_use_grip_at`), a mark (select/drag), a
        free spot. There Schritt 1 does what the current tool does
        (`_use_mark_tool_at`), Schritt 2 inserts the chosen value
        (`_apply_results_value_at`). A text being typed is finished first;
        a click on a free spot then only ends it and sets nothing new.
        """
        if not self._correction_mode_active:
            return None
        ended_text = self._leave_mark_text()
        self._correction_canvas.focus_set()
        self._mark_gesture = None
        canvas_x, canvas_y = self._correction_canvas_point(event)

        if self._supersymbol_filter_active:
            self._apply_supersymbol_at_canvas_position(canvas_x, canvas_y)
            return EventResult.HANDLED

        if self._use_grip_at(canvas_x, canvas_y):
            return EventResult.HANDLED

        annotation_id = self._mark_layer.mark_at(canvas_x, canvas_y)
        if annotation_id is not None and not self._pen_draws_over(annotation_id):
            self._begin_correction_annotation_drag(
                annotation_id, canvas_x, canvas_y, alt_override=self._event_has_alt_modifier(event)
            )
            return EventResult.HANDLED

        if ended_text:
            return EventResult.HANDLED
        if self._correction_in_results_step():
            self._apply_results_value_at(canvas_x, canvas_y)
        else:
            self._use_mark_tool_at(canvas_x, canvas_y, over=annotation_id)
        return EventResult.HANDLED

    def _use_mark_tool_at(self, canvas_x: float, canvas_y: float, *, over: str | None) -> None:
        """What the current tool does at a press in Schritt 1: write a text, draw a stroke, a line or a shape, or set a symbol.

        ``over`` is the mark that lies there; only the pen gets so far then (`_pen_draws_over`).
        """
        tool = self._mark_tool()
        if tool.kind is MarkKind.TEXT:
            self._begin_new_text(canvas_x, canvas_y)
        elif tool.kind is MarkKind.INK:
            self._begin_ink(canvas_x, canvas_y, over)
        elif tool.resize in _DRAWING_HINTS:
            if self._begin_drawing(canvas_x, canvas_y, tool):
                self._status_var.set(f"{tool.label}: {_DRAWING_HINTS[tool.resize]}")
        elif self._place_annotation_from_canvas(canvas_x=canvas_x, canvas_y=canvas_y, kind=tool.kind, content=tool.content):
            self._status_var.set(f"Markierung gesetzt: {tool.label}")

    def _begin_correction_annotation_drag(self, annotation_id: str, canvas_x: float, canvas_y: float, *, alt_override: bool) -> None:
        """Select the mark ``annotation_id`` grabbed at canvas ``(canvas_x, canvas_y)`` and remember the drag start.

        The drag starts in the mark's own segment; it switches region while
        dragged over another crop (`_on_correction_canvas_drag`).
        """
        self._mark_selection.select(annotation_id)
        annotation = self._annotation_by_id(annotation_id)
        segment = self._segment_for_annotation(annotation) if annotation is not None else None
        pdf_pos = self._canvas_to_pdf_coords(canvas_x, canvas_y, segment)
        if annotation is not None and segment is not None and pdf_pos is not None and self._current_exam is not None:
            self._mark_gesture = MoveMark(
                annotation_id=annotation_id,
                segment=segment,
                before_payload=self._current_exam.to_dict(),
                description="Markierung verschoben",
                grab_offset=(annotation.x - pdf_pos[0], annotation.y - pdf_pos[1]),
                alone=alt_override,
            )
        self._render_correction_annotations()

    def _on_correction_canvas_drag(self, event):
        """The pointer moved with the button held: carry on the running gesture."""
        gesture = self._mark_gesture
        if not self._correction_mode_active or self._current_exam is None or gesture is None:
            return None
        if isinstance(gesture, DrawInk):
            self._continue_ink(gesture, self._correction_canvas_point(event))
        elif isinstance(gesture, TransformMark):
            held = event.modifiers
            free = isinstance(held, KeyModifiers) and held.shift
            self._transform_mark(gesture, self._correction_canvas_point(event), free=free)
        else:
            self._drag_mark(gesture, *self._correction_canvas_point(event))
        return EventResult.HANDLED

    def _moving_followers(self, annotation: PdfAnnotation) -> list[PdfAnnotation]:
        """The other members of the sync group whose place follows this mark (none for a detached one)."""
        if annotation.position_detached:
            return []
        return [item for item in self._sync_group_members(annotation, include_detached=False) if item is not annotation]

    def _drag_mark(self, gesture: MoveMark, canvas_x: float, canvas_y: float) -> None:
        """Live-move the dragged mark (or its sync group); it stays inside a region and follows the cursor's region.

        The point is always clamped into the crop of its region, and over
        another region's crop the mark (or its whole group) is re-homed
        there - see `_drag_target_segment` for which switches are allowed and
        `move_annotations` for the rule. When the segment changes, the grab
        offset is rescaled so the mark keeps its on-screen distance to the
        cursor.
        """
        annotation = self._annotation_by_id(gesture.annotation_id)
        if annotation is None:
            return
        is_synced = bool(annotation.sync_group_id)
        moves_whole_group = is_synced and not gesture.alone and not annotation.position_detached
        segment = self._drag_target_segment(canvas_y, gesture.segment, moves_whole_group=moves_whole_group, is_synced=is_synced)
        if segment != gesture.segment:
            factor = gesture.segment.scale / segment.scale
            gesture.grab_offset = (gesture.grab_offset[0] * factor, gesture.grab_offset[1] * factor)
            gesture.segment = segment
        pdf_pos = self._canvas_to_pdf_coords(canvas_x, canvas_y, segment)
        if pdf_pos is None:
            return
        followers = self._moving_followers(annotation) if moves_whole_group else []
        moved = move_annotations(
            annotation,
            followers,
            pdf_pos[0] + gesture.grab_offset[0],
            pdf_pos[1] + gesture.grab_offset[1],
            self._move_target_for_segment(segment),
            self._selected_correction_task()[0] or "",
        )
        if not moved:
            return
        if is_synced and gesture.alone:
            annotation.position_detached = True
        gesture.changed = True
        self._redraw_marks([annotation, *followers])

    def _on_correction_canvas_release(self, event):
        """End the gesture: save what it changed as one undo step.

        A gesture that changed nothing (a plain click to select) saves
        nothing. A drag aborted by focus loss (``event`` is ``None``) ends
        here as well, so what is shown and what is saved never differ. A
        click with a drawing tool sets the line or shape in its standard size.
        """
        gesture, self._mark_gesture = self._mark_gesture, None
        if not self._correction_mode_active:
            return None
        if isinstance(gesture, DrawInk):
            self._end_ink(gesture, lost=event is None)
            return EventResult.HANDLED
        if isinstance(gesture, TransformMark) and gesture.pending is not None:
            if event is not None:
                self._place_annotation(gesture.pending)
            return EventResult.HANDLED
        if gesture is not None and gesture.changed and self._current_exam is not None and self._controller is not None:
            updated = self._controller.commit_annotation_gesture_immediate(
                exam=self._current_exam, before_payload=gesture.before_payload, description=gesture.description
            )
            if updated is not None:
                self._current_exam = updated
                self._status_var.set(gesture.description)
            # Also after a failed save: the controller rolled the marks back
            # to the drag start, the canvas still shows the live position.
            self._render_correction_annotations()
        return EventResult.HANDLED
