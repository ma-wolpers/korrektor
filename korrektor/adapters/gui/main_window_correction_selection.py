"""Several marks at once: selecting them, moving them together, duplicating.

==========================  ==================================================================
Shift+click on a mark       select it as well, or take it out
Shift+drag on a free spot   selection rectangle; marks that lie in it as a whole are added
the same with "Auswählen"   without Shift: they are selected instead of the ones before
drag a selected mark        moves all selected ones, a mere click selects only this one
Ctrl+drag                   moves copies and leaves the originals
Ctrl+D                      copies a little beside the originals
==========================  ==================================================================

What the commands in the drawer "Auswählen" and the colour do with several marks is their own matter
(`MainWindowCorrectionMarkersTransformMixin`): each mark is changed around its own centre.

GRENZE(mehrfachauswahl): several marks have no common frame with grips, each stays in its own
Bereich while they are moved together, and Durchdrücken works on one mark only.

GRENZE(umschalt-ziehen): With a tool that draws, Shift at the press always means the selection rectangle. A line that
must not snap is therefore begun without Shift, which is pressed while drawing.
"""

from __future__ import annotations

import math

from korrektor.adapters.gui.mark_gesture import CLICK_WAY_PX, MovedMark, MoveMarks, Point, SelectArea
from korrektor.core.domain.annotation_move import clamp_into_box, duplicate_shift, shared_way
from korrektor.core.domain.mark_factory import clone_mark
from korrektor.core.domain.mark_labels import counted_marks
from korrektor.core.domain.models import PdfAnnotation


class MainWindowCorrectionSelectionMixin:
    """Selection of several marks on the correction canvas and what is done with all of them."""

    def _selected_correction_annotations(self) -> list[PdfAnnotation]:
        """All selected marks that are shown, bottom to top."""
        ids = self._mark_selection.ids
        return [item for item in self._current_correction_annotations() if item.annotation_id in ids] if ids else []

    # -- Shift: selecting ----------------------------------------------------------

    def _extend_selection_at(self, mark_id: str | None, place: Point) -> None:
        """Shift+press: take the mark in or out; on a free spot begin the selection rectangle."""
        if mark_id is None:
            self._begin_selection_area(place, keeping=self._mark_selection.ids)
            self._status_var.set("Auswahlrahmen aufziehen: Was ganz darin liegt, kommt zur Auswahl dazu")
            return
        self._mark_selection.toggle(mark_id)
        self._render_correction_annotations()

    def _begin_selection_area(self, place: Point, *, keeping: tuple[str, ...] = ()) -> None:
        """A press on a free spot from which a selection rectangle can be pulled up; without pulling, only ``keeping`` is selected."""
        self._mark_gesture = SelectArea(start=place, before=keeping)
        if keeping != self._mark_selection.ids:
            self._mark_selection.select(*keeping)
            self._render_correction_annotations()

    def _pull_selection_area(self, gesture: SelectArea, pointer: Point) -> None:
        """The rectangle reaches to the pointer now; the selection is what was selected before plus its content."""
        self._mark_selection.select(*gesture.before)
        self._mark_selection.add(self._mark_layer.marks_in((*gesture.start, *pointer)))
        self._show_mark_frame(band=(*gesture.start, *pointer))

    # -- moving together -------------------------------------------------------------

    def _begin_moving_marks(self, clicked: str, place: Point, *, alone: bool, copies: bool) -> None:
        """Take hold of all selected marks at ``place``.

        Args:
            clicked: The mark under the pointer.
            place: The press on the canvas.
            alone: Alt: the copies on other persons' pages stay where they are.
            copies: Ctrl: move copies, which join the exam with the first real movement.
        """
        originals = self._selected_correction_annotations()
        before_payload = self._current_exam.to_dict()
        marks = [clone_mark(mark) for mark in originals] if copies else originals
        self._mark_gesture = MoveMarks(
            before_payload=before_payload,
            description=f"{counted_marks(len(marks))} {'dupliziert' if copies else 'verschoben'}",
            grab=place,
            pending=marks if copies else [],
            clicked=clicked,
            marks=[
                MovedMark(
                    mark=mark,
                    start=(mark.x, mark.y),
                    segment=self._segment_for_annotation(mark),
                    followers=[] if alone else [(item, (item.x, item.y)) for item in self._moving_followers(mark)],
                )
                for mark in marks
            ],
            alone=alone,
        )

    def _move_marks(self, gesture: MoveMarks, pointer: Point) -> None:
        """Live-move all of them by the same way, as far as every one of them can go in its own Bereich."""
        if not gesture.changed and math.dist(pointer, gesture.grab) < CLICK_WAY_PX:
            return
        way = shared_way(
            [(moved.start, moved.segment.clip_box, moved.segment.scale) for moved in gesture.marks],
            (pointer[0] - gesture.grab[0], pointer[1] - gesture.grab[1]),
        )
        for moved in gesture.marks:
            shift = way[0] / moved.segment.scale, way[1] / moved.segment.scale
            for mark, (x, y) in ((moved.mark, moved.start), *moved.followers):
                mark.x, mark.y = clamp_into_box(x + shift[0], y + shift[1], moved.segment.clip_box)
            if gesture.alone and moved.mark.sync_group_id:
                moved.mark.position_detached = True
        gesture.changed = True
        self._redraw_marks([moved.mark for moved in gesture.marks])

    # -- duplicating -------------------------------------------------------------------

    def _duplicate_selected_marks(self) -> bool:
        """Ctrl+D: copies of the selected marks a little below on the right, which are selected then."""
        marks = self._marks_to_change()
        if not marks:
            return False
        dx, dy = duplicate_shift([((mark.x, mark.y), self._segment_for_annotation(mark).clip_box) for mark in marks])
        copies = [clone_mark(mark, x=mark.x + dx, y=mark.y + dy) for mark in marks]
        return self._add_marks(copies, f"{counted_marks(len(copies))} dupliziert")
