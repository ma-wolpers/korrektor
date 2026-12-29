"""Right click on the correction canvas: the commands for the mark under the pointer.

On a free spot of a Bereich the toolbox opens instead (`main_window_correction_toolbox.py`). The menu is bw-gui's ``show_context_menu``. Every row calls a command that also has a button or
a key, on the marks selected at that moment; the menu itself changes nothing but the selection.
"""

from __future__ import annotations

from korrektor.adapters.gui.main_window_types import CorrectionSegment
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_transform import flipped_horizontally, flipped_vertically
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.events import EventResult
from bw_gui.contracts.screen_geometry import Point
from bw_gui.menu import MenuItem, show_context_menu


class MainWindowCorrectionContextMenuMixin:
    """The right-click menu of the correction canvas."""

    def _on_correction_canvas_menu(self, event):
        """Select what lies under the pointer and open the menu for it.

        A text being typed is finished first, as with any click beside it. A mark that belongs to
        a selection of several keeps that selection; a free spot clears it and offers the signs
        for that place, or pasting only where no sign can stand (Schritt 2). While a mark is being dragged, and in the Supersymbol preview, nothing opens.
        """
        if not self._correction_mode_active or self._supersymbol_filter_active or self._mark_gesture is not None:
            return None
        self._tool_bar.close_drawer()
        self._leave_mark_text()
        self._correction_canvas.focus_set()
        x, y = self._correction_canvas_point(event)
        mark_id = self._mark_layer.mark_at(x, y)
        if mark_id is None:
            self._mark_selection.clear()
        elif mark_id not in self._mark_selection.ids:
            self._mark_selection.select(mark_id)
        self._render_correction_annotations()
        at, segment = Point(event.x_root, event.y_root), self._segment_at(y)
        if mark_id is None and segment is not None and segment.region_id:
            self._open_correction_toolbox(at, (x, y), segment)
        else:
            show_context_menu(self._correction_canvas, self._mark_menu_items(self._selected_correction_annotations(), segment), at)
        return EventResult.HANDLED

    def _mark_menu_items(self, marks: list[PdfAnnotation], segment: CorrectionSegment | None) -> list[MenuItem]:
        """Rows for these selected marks (none: a free spot) and the Bereich or page under the pointer."""
        paste = self._paste_menu_item(segment)
        if not marks:
            return [paste]
        separator = MenuItem("separator")
        rows = [
            MenuItem("command", self._menu_label("Kopieren", UiIntent.CORRECTION_COPY_ANNOTATION), self._copy_selected_correction_annotation),
            MenuItem("command", self._menu_label("Ausschneiden", UiIntent.CORRECTION_CUT_ANNOTATION), self._cut_selected_correction_annotation),
            MenuItem("command", self._menu_label("Duplizieren", UiIntent.CORRECTION_DUPLICATE_ANNOTATION), self._duplicate_selected_marks),
            paste,
            separator,
        ]
        if len(marks) == 1:
            rows = [*self._text_menu_items(marks[0]), *rows, *self._sync_menu_items(marks[0]), separator]
        if any(mark.annotation_type != MarkKind.TEXT for mark in marks):  # mirrored letters would be mirror writing
            rows += [
                MenuItem("command", label, lambda change=change: self._reorient_selected_correction_annotation(change, mirrors=True))
                for label, change in (("Horizontal spiegeln", flipped_horizontally), ("Vertikal spiegeln", flipped_vertically))
            ]
            rows.append(separator)
        rows.append(MenuItem("command", self._menu_label("Löschen", UiIntent.DETAIL_DELETE), self._delete_selected_correction_annotation))
        return rows

    def _paste_menu_item(self, segment: CorrectionSegment | None) -> MenuItem:
        """Pasting into the Bereich or page that was clicked; greyed out while nothing is copied."""
        label = self._menu_label("Einfügen", UiIntent.CORRECTION_PASTE_ANNOTATION)
        if not self._annotation_clipboard:
            return MenuItem("disabled", label)
        return MenuItem("command", label, lambda: self._paste_correction_annotation(segment))

    def _text_menu_items(self, mark: PdfAnnotation) -> list[MenuItem]:
        """Rewriting, for a typed text only: an inserted value follows the points."""
        if not mark.is_free_text:
            return []
        return [MenuItem("command", "Text bearbeiten", lambda: self._edit_mark_text(mark)), MenuItem("separator")]

    def _sync_menu_items(self, mark: PdfAnnotation) -> list[MenuItem]:
        """Pressing through to all persons, or the two ways out of it."""
        if not mark.sync_group_id:
            return [MenuItem("command", "Durchdrücken", self._toggle_selected_annotation_sync)]
        return [
            MenuItem("command", "Durchdrücken aufheben (Kopien entfernen)", self._toggle_selected_annotation_sync),
            MenuItem("command", "Nur diese Markierung entkoppeln", self._detach_selected_annotation_from_sync),
        ]
