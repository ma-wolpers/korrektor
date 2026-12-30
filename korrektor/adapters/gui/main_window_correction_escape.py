"""Escape in the correction: one thing at a time, and leaving comes last (Mixin).

Before a key press leaves the whole correction, it ends what is going on there. A popup, the text
being typed on the page and an input field come even earlier; they take the key themselves or
through `_on_escape`. So does a drag: bw-gui's ``bind_drag`` offers it the key first.
"""

from __future__ import annotations

from korrektor.adapters.gui.mark_gesture import DrawInk, SelectArea
from korrektor.core.domain.models import ExamProject

from bw_gui.contracts.pointer import CancelReason


class MainWindowCorrectionEscapeMixin:
    """The steps Escape goes through in the correction view."""

    def _escape_in_correction(self) -> None:
        """Do the first that applies: stop "Kreuze lesen", deselect, end the Supersymbol preview, leave the correction."""
        if self._cancel_checkbox_reading():
            return
        if self._mark_selection.ids:
            self._mark_selection.clear()
            self._render_correction_annotations()
        elif self._supersymbol_filter_active:
            self._cancel_supersymbol_filter()
            self._status_var.set("Supersymbol-Vorschau beendet")
        else:
            self._stop_correction_mode()

    def _on_correction_canvas_cancel(self, reason: CancelReason) -> None:
        """The drag ends without a release: Escape takes it back, a lost window keeps it like a release."""
        if reason is CancelReason.ESCAPE:
            self._abort_mark_gesture()
        else:
            self._on_correction_canvas_release(None)

    def _abort_mark_gesture(self) -> None:
        """Take back what the held mouse button has done since the press.

        The marks were changed live in the open exam but not saved, so the snapshot of the
        press is the whole way back and there is no undo step.
        """
        gesture, self._mark_gesture = self._mark_gesture, None
        if gesture is None:
            return
        if isinstance(gesture, DrawInk):
            if gesture.item is not None:
                self._correction_canvas.delete(gesture.item)
        elif isinstance(gesture, SelectArea):
            self._mark_selection.select(*gesture.before)
        elif gesture.changed:
            self._current_exam.pdf_annotations = ExamProject.from_dict(gesture.before_payload).pdf_annotations
        self._render_correction_annotations()
        self._status_var.set("Abgebrochen")
