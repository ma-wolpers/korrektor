"""Mouse on the correction canvas: press, drag, release (bw-gui ``bind_drag``).

One press, one decision (`_on_correction_canvas_press`). What the press began is one
`MarkGesture` object in ``_mark_gesture``; ``None`` means that no button is held. The exam
object is changed live while dragging, but saved only once on release, so one gesture is one
undo step.
"""

from __future__ import annotations

import math

from korrektor.adapters.gui.mark_gesture import CLICK_WAY_PX, DrawInk, MarkGesture, MoveMark, MoveMarks, Point, SelectArea, TransformMark
from korrektor.core.domain.annotation_move import move_annotations
from korrektor.core.domain.mark_factory import clone_mark
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import Resize
from korrektor.core.domain.mark_tools import SELECT_TOOL, MarkTool, Tool
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts import KeyModifiers
from bw_gui.contracts.events import EventResult

_NO_KEYS = KeyModifiers()
_PEN_HINT = "mit gedrückter Maustaste zeichnen"
_DRAWING_HINTS = {
    Resize.LENGTH: "bis ans Ende ziehen (Umschalt: ohne Einrasten)",
    Resize.BOX: "bis zur gegenüberliegenden Ecke ziehen",
}


class MainWindowCorrectionGesturesMixin:
    """Select, place and drag marks on the correction canvas."""

    @staticmethod
    def _held_at_press(event) -> KeyModifiers:
        """The modifier keys held at the press (bw-gui modifier contract); none if that is unknown."""
        modifiers = event.start_modifiers
        return modifiers if isinstance(modifiers, KeyModifiers) else _NO_KEYS

    @classmethod
    def _event_has_alt_modifier(cls, event) -> bool:
        """Alt held when the drag started.

        Formerly a raw ``event.state`` mask that also treated 0x0008 as Alt - on win32
        that bit is NumLock, so with NumLock on every drag detached the mark from its
        sync group.
        """
        return cls._held_at_press(event).alt

    def _correction_canvas_point(self, event) -> Point:
        """Mouse position in coordinates of the scrolled correction canvas."""
        return float(self._correction_canvas.canvasx(event.x)), float(self._correction_canvas.canvasy(event.y))

    def _on_correction_canvas_press(self, event):
        """Handle a press on the correction canvas (``DragEvent``).

        Supersymbol preview: apply it. Otherwise the first that applies: a
        grip of the selected mark (`_use_grip_at`), Shift for selecting
        several (`_extend_selection_at`), a mark (`_grab_mark`), a
        free spot. There Schritt 1 does what the current tool does
        (`_use_tool_at`), Schritt 2 inserts the chosen value
        (`_apply_results_value_at`). A text being typed is finished first;
        a click on a free spot then only ends it and sets nothing new.
        """
        if not self._correction_mode_active:
            return None
        self._tool_bar.close_drawer()  # this press is used up here, so the bar never sees it
        ended_text = self._leave_mark_text()
        self._correction_canvas.focus_set()
        self._mark_gesture = None
        canvas_x, canvas_y = self._correction_canvas_point(event)

        if self._supersymbol_filter_active:
            self._apply_supersymbol_at_canvas_position(canvas_x, canvas_y)
            return EventResult.HANDLED

        if self._use_grip_at(canvas_x, canvas_y):
            return EventResult.HANDLED

        held = self._held_at_press(event)
        annotation_id = self._mark_layer.mark_at(canvas_x, canvas_y)
        if held.shift and not ended_text:
            self._extend_selection_at(annotation_id, (canvas_x, canvas_y))
            return EventResult.HANDLED
        if annotation_id is not None and not self._pen_draws_over(annotation_id):
            self._grab_mark(annotation_id, (canvas_x, canvas_y), alone=held.alt, copies=held.control)
            return EventResult.HANDLED

        if ended_text:
            return EventResult.HANDLED
        if self._correction_in_results_step():
            self._apply_results_value_at(canvas_x, canvas_y)
        else:
            self._use_tool_at(self._correction_tool, canvas_x, canvas_y, over=annotation_id)
        return EventResult.HANDLED

    def _use_tool_at(self, tool: Tool, canvas_x: float, canvas_y: float, *, over: str | None = None) -> None:
        """What ``tool`` does at a press in Schritt 1: write a text or set a ready one, draw a stroke, a line or a shape, or set a symbol.

        `SELECT_TOOL` finds no mark here: it takes the selection away and may pull up a rectangle. ``over`` is the mark that
        lies there; only the pen gets so far then (`_pen_draws_over`).
        """
        if tool is SELECT_TOOL:
            self._begin_selection_area((canvas_x, canvas_y))
        elif tool.kind is MarkKind.TEXT and tool.content:
            self._set_ready_text(canvas_x, canvas_y, tool.content)
        elif tool.kind is MarkKind.TEXT:
            self._begin_new_text(canvas_x, canvas_y)
        elif tool.kind is MarkKind.INK:
            self._begin_ink(canvas_x, canvas_y, over)
        elif tool.resize in _DRAWING_HINTS:
            if self._begin_drawing(canvas_x, canvas_y, tool):
                self._status_var.set(f"{tool.label}: {_DRAWING_HINTS[tool.resize]}")
        elif self._place_annotation_from_canvas(canvas_x=canvas_x, canvas_y=canvas_y, kind=tool.kind, content=tool.content):
            self._status_var.set(f"Markierung gesetzt: {tool.label}")

    @staticmethod
    def _drawing_hint(tool: MarkTool) -> str | None:
        """How to draw with a tool that needs a stroke of the mouse; ``None`` for one that sets its mark by a click."""
        return _PEN_HINT if tool.kind is MarkKind.INK else _DRAWING_HINTS.get(tool.resize)

    def _grab_mark(self, annotation_id: str, place: Point, *, alone: bool, copies: bool) -> None:
        """Take hold of a mark: of several selected ones together, else select it and drag it alone.

        A single drag starts in the mark's own segment; it switches region while
        dragged over another crop (`_drag_mark`).

        Args:
            annotation_id: The mark under the pointer.
            place: The press on the canvas.
            alone: Alt: the other members of the sync group stay where they are.
            copies: Ctrl: drag a copy, the original stays.
        """
        if annotation_id in self._mark_selection.ids and self._mark_selection.single is None:
            self._begin_moving_marks(annotation_id, place, alone=alone, copies=copies)
            return
        self._mark_selection.select(annotation_id)
        annotation = self._annotation_by_id(annotation_id)
        segment = self._segment_for_annotation(annotation) if annotation is not None else None
        pdf_pos = self._canvas_to_pdf_coords(*place, segment)
        if annotation is not None and segment is not None and pdf_pos is not None and self._current_exam is not None:
            dragged = clone_mark(annotation) if copies else annotation
            self._mark_gesture = MoveMark(
                before_payload=self._current_exam.to_dict(),
                description="Markierung dupliziert" if copies else "Markierung verschoben",
                grab=place,
                pending=[dragged] if copies else [],
                annotation_id=dragged.annotation_id,
                segment=segment,
                grab_offset=(annotation.x - pdf_pos[0], annotation.y - pdf_pos[1]),
                alone=alone,
            )
        self._render_correction_annotations()

    def _pending_joined(self, gesture: MarkGesture, pointer: Point) -> bool:
        """Bring the gesture's new marks onto the page once the pointer really moved; ``False`` while it did not."""
        if gesture.pending:
            if math.dist(pointer, gesture.grab) < CLICK_WAY_PX:
                return False
            self._current_exam.pdf_annotations.extend(gesture.pending)
            self._mark_selection.select(*(mark.annotation_id for mark in gesture.pending))
            gesture.pending, gesture.changed = [], True
            self._render_correction_annotations()
        return True

    def _on_correction_canvas_drag(self, event):
        """The pointer moved with the button held: carry on the running gesture."""
        gesture = self._mark_gesture
        if not self._correction_mode_active or self._current_exam is None or gesture is None:
            return None
        pointer = self._correction_canvas_point(event)
        if isinstance(gesture, DrawInk):
            self._continue_ink(gesture, pointer)
        elif isinstance(gesture, SelectArea):
            self._pull_selection_area(gesture, pointer)
        elif not self._pending_joined(gesture, pointer):
            pass
        elif isinstance(gesture, TransformMark):
            held = event.modifiers
            self._transform_mark(gesture, pointer, free=isinstance(held, KeyModifiers) and held.shift)
        elif isinstance(gesture, MoveMarks):
            self._move_marks(gesture, pointer)
        else:
            self._drag_mark(gesture, *pointer)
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
        click with a drawing tool sets the line or shape in its standard size;
        a click on one of several selected marks selects only that one.
        """
        gesture, self._mark_gesture = self._mark_gesture, None
        if not self._correction_mode_active:
            return None
        if isinstance(gesture, DrawInk):
            self._end_ink(gesture, lost=event is None)
            return EventResult.HANDLED
        if gesture is None or isinstance(gesture, SelectArea):
            if gesture is not None:
                self._render_correction_annotations()
            return EventResult.HANDLED
        if not gesture.changed:
            if event is not None and isinstance(gesture, TransformMark) and gesture.pending:
                self._add_marks(gesture.pending, "Markierung gesetzt")
            elif event is not None and isinstance(gesture, MoveMarks):
                self._mark_selection.select(gesture.clicked)
                self._render_correction_annotations()
            return EventResult.HANDLED
        if self._current_exam is not None and self._controller is not None:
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
