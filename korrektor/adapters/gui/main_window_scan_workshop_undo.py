"""Scan-Werkstatt: what Strg+Z/Strg+Y and the menu "Bearbeiten" mean while it is open.

The steps themselves are recorded by the session (`scan_workshop_history`), the
choice between them and the app-wide history is made by the controller
(`UiIntentControllerHistoryMixin._next_step`). This mixin only tells the
controller what applies in the current view, and draws the result.
"""

from __future__ import annotations

from collections.abc import Callable

from korrektor.adapters.undo import UndoScope

from bw_gui.contracts.events import EventResult
from bw_gui.runtime import accepts_text_input


class MainWindowScanWorkshopUndoMixin:
    """Undo/redo of the Scan-Werkstatt; never leaves the view by itself."""

    def _scan_undo_scope(self) -> UndoScope | None:
        """The scope of the open Werkstatt, ``None`` in every other view (then the app-wide history applies alone).

        From here only steps made in the Werkstatt of *this* exam are
        reachable (Übernehmen, Wiederherstellen, Seitenzahl übernehmen), and
        only without pending edits: they exchange the files, which would drop
        the edits.
        """
        session, exam = self._scan_session, self._current_exam
        if self._active_view != "scan_workshop" or session is None or exam is None:
            return None
        return UndoScope(
            history=session.history,
            reaches=lambda action: action.scan_exam_id == exam.exam_id and not session.changed_pdfs(),
            place="in der Scan-Werkstatt",
            blocked_text="Auto-Justierung läuft - Rückgängig geht erst danach (Esc bricht ab)" if self._scan_auto_running() else None,
        )

    def refresh_scan_edits(self) -> None:
        """Draw the Werkstatt again after a step of its pending edits (nothing is loaded)."""
        self._render_scan_workshop()

    def _history_key_applies(self, event) -> bool:
        """Whether Strg+Z/Strg+Y belong to the app and not to the focused text field.

        A text field keeps its own undo, so correcting a typo never undoes an
        app action. The degree and shift fields of the Werkstatt have none of
        their own; there the keys work like anywhere else in the view.
        """
        widget = event.widget
        if not accepts_text_input(widget):
            return True
        view = self._scan_view
        return self._active_view == "scan_workshop" and widget in (view.degree_entry, *view.shift_entries)

    def _run_history_step(self, step: Callable[[], bool]) -> EventResult:
        """Strg+Z/Strg+Y and the menu: run ``controller.undo``/``redo``; a value just typed in a Werkstatt field counts first."""
        if self._active_view == "scan_workshop" and not self._scan_auto_running():
            self._flush_typed_scan_fields()
        step()
        return EventResult.HANDLED

    def _flush_typed_scan_fields(self) -> None:
        """Apply what was typed in a degree/shift field but is still waiting for its delay."""
        if self._scan_view.degree_flush is not None:
            self._flush_scan_degree()
        if self._scan_view.shift_flush is not None:
            self._flush_scan_shift()
