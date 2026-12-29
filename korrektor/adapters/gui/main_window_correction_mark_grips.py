"""Grips of the selected mark: size, length, angle, mirroring - and drawing a line from A to B.

The frame and the arithmetic come from bw-gui (``TransformFrame``, ``oriented_box.dragged``);
here a changed box becomes a mark's data again:

==================  =====================================================================
corner              ``font_size`` (whole mark, proportions stay)
end of a line       ``geometry`` (length) and ``rotation_deg``; the line width stays
turning point       ``rotation_deg``, in 15° steps, freely with Shift
mirror arrows       the same command as the buttons in "Auswahl"
==================  =====================================================================

Size, length and angle hold for the whole sync group, like the buttons. The place follows the
rule of moving a mark (`move_annotations`), so a mark never leaves its region.
"""

from __future__ import annotations

import math

from korrektor.adapters.gui.mark_gesture import Point, TransformMark
from korrektor.core.domain.annotation_move import move_annotations
from korrektor.core.domain.mark_geometry import LineExtent
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_transform import clamp_mark_size, flipped_horizontally, flipped_vertically, snap_rotation_deg, wrap_rotation_deg
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.oriented_box import Grip, GripKind, OrientedBox, dragged, scaled_by
from bw_gui.widgets import corner_grips, end_grips

LINE_SNAP_DEG = 3.0
"""A line that is this close to level or upright becomes exactly that (not with Shift)."""
MIN_LINE_LENGTH_PT = 6.0
MIN_LINE_DRAG_PX = 5.0
"""Shorter ways are a click: the line is set in its standard length."""

_FLIPS = {GripKind.FLIP_HORIZONTAL: flipped_horizontally, GripKind.FLIP_VERTICAL: flipped_vertically}
_DESCRIPTIONS = {
    GripKind.SCALE: "Markierungsgröße geändert",
    GripKind.END: "Linie geändert",
    GripKind.ROTATE: "Markierung gedreht",
}


class MainWindowCorrectionMarkGripsMixin:
    """The frame around the selected mark and what dragging its grips does."""

    def _show_mark_frame(self) -> None:
        """Show the frame with the fitting grips around the selected mark, or hide it."""
        annotation = self._annotation_by_id(self._mark_selection.single or "")
        box = self._mark_layer.box(annotation.annotation_id) if annotation is not None else None
        if box is None:
            self._mark_frame.hide()
        elif isinstance(annotation.geometry, LineExtent):
            self._mark_frame.show(box, end_grips(), rotate=False)
        else:
            self._mark_frame.show(box, corner_grips(), flips=annotation.annotation_type != MarkKind.TEXT)

    def _use_grip_at(self, canvas_x: float, canvas_y: float) -> bool:
        """Take the grip at a canvas position (a mirror arrow acts at once); ``False`` if there is none."""
        grip = self._mark_frame.grip_at(canvas_x, canvas_y)
        annotation = self._selected_correction_annotation()
        if grip is None or annotation is None or self._current_exam is None:
            return False
        if grip.kind in _FLIPS:
            self._reorient_selected_correction_annotation(_FLIPS[grip.kind], mirrors=True)
            return True
        self._mark_gesture = TransformMark(
            annotation_id=annotation.annotation_id,
            segment=self._segment_for_annotation(annotation),
            before_payload=self._current_exam.to_dict(),
            description=_DESCRIPTIONS[grip.kind],
            grip=grip,
            grab=(canvas_x, canvas_y),
            box=self._mark_layer.box(annotation.annotation_id),
            font_size=annotation.font_size,
        )
        return True

    def _begin_line(self, canvas_x: float, canvas_y: float, content: str) -> bool:
        """Start drawing the line ``content`` at a canvas position; ``False`` beside every region."""
        pending = self._new_annotation_at(canvas_x, canvas_y, MarkKind.SYMBOL, content)
        if pending is None or self._current_exam is None:
            return False
        segment = self._segment_for_annotation(pending)
        self._mark_gesture = TransformMark(
            annotation_id=pending.annotation_id,
            segment=segment,
            before_payload=self._current_exam.to_dict(),
            description="Markierung gesetzt",
            grip=Grip(GripKind.END, 1),
            grab=(canvas_x, canvas_y),
            box=OrientedBox(*self._pdf_to_canvas_coords(pending.x, pending.y, segment), 0.0, 1.0),
            font_size=pending.font_size,
            pending=pending,
        )
        return True

    def _transform_mark(self, gesture: TransformMark, pointer: Point, *, free: bool) -> None:
        """One step of a dragged grip.

        Args:
            gesture: The running gesture.
            pointer: Mouse position on the canvas.
            free: Shift is held: no angle snaps.
        """
        if gesture.pending is not None:
            if math.dist(pointer, gesture.grab) < MIN_LINE_DRAG_PX:
                return
            self._current_exam.pdf_annotations.append(gesture.pending)
            self._mark_selection.select(gesture.annotation_id)
            gesture.pending, gesture.changed = None, True
            self._render_correction_annotations()
        annotation = self._annotation_by_id(gesture.annotation_id)
        if annotation is None or (pointer == gesture.grab and not gesture.changed):
            return
        scale = gesture.segment.scale
        box = dragged(
            gesture.box,
            gesture.grip,
            gesture.grab,
            pointer,
            least=MIN_LINE_LENGTH_PT * scale if gesture.grip.kind is GripKind.END else 1.0,
            axis_tolerance_deg=0.0 if free else LINE_SNAP_DEG,
        )
        group = self._sync_group_members(annotation, include_detached=True)
        if gesture.grip.kind is GripKind.ROTATE:
            self._turn_marks(group, box.angle_deg if free else snap_rotation_deg(box.angle_deg))
        else:
            if gesture.grip.kind is GripKind.SCALE:
                size = clamp_mark_size(round(gesture.font_size * box.width / gesture.box.width, 1))
                box = scaled_by(gesture.box, size / gesture.font_size, gesture.grip.h, gesture.grip.v)
                for mark in group:
                    mark.font_size = size
            else:
                self._turn_marks(group, box.angle_deg)
                for mark in group:
                    mark.geometry = LineExtent(round(box.width / scale, 2))
            followers = self._moving_followers(annotation)
            x, y = self._canvas_to_pdf_coords(box.cx, box.cy, gesture.segment)
            move_annotations(
                annotation, followers, x, y, self._move_target_for_segment(gesture.segment), self._selected_correction_task()[0] or ""
            )
        gesture.changed = True
        self._redraw_marks(group)

    @staticmethod
    def _turn_marks(marks: list[PdfAnnotation], angle_deg: float) -> None:
        """Give all ``marks`` this angle."""
        for mark in marks:
            mark.rotation_deg = wrap_rotation_deg(angle_deg)
