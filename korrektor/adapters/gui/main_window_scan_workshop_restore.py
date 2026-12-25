"""Scan-Werkstatt: button „Originale wiederherstellen…“ - choose an earlier state, confirm, go back.

The window only asks; what is possible and what gets lost is decided by
`UiIntentControllerRestoreMixin` (rules: `core/domain/restore_state.py`).
"""

from __future__ import annotations

from collections.abc import Sequence

from bw_gui.dialogs import ChoiceOption

from korrektor.adapters.gui.dialog_services import choicedialog, messagebox
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.ui_intent_controller_restore import RestorePlan, RestoreRefused
from korrektor.core.domain.models import ExamProject
from korrektor.infrastructure.pdf.restore_points import RestorePoint

_TITLE = "Originale wiederherstellen"
_MAX_OFFERED = 8
"""States offered at once: the oldest one and the newest others (each is a button)."""


def restore_options(points: Sequence[RestorePoint]) -> list[ChoiceOption]:
    """Buttons for the states in ``points`` (oldest first): newest on top, the untouched originals always last."""
    newest = list(points[1:])[-(_MAX_OFFERED - 1):]
    options = [ChoiceOption(point.key, f"Stand vor {point.label()}", f"Danach kam: {point.description}") for point in reversed(newest)]
    oldest = points[0]
    return [*options, ChoiceOption(oldest.key, "Unbearbeitete Originale", f"Stand vor {oldest.label()}. Danach kam: {oldest.description}")]


def restore_question(plan: RestorePlan, pending_persons: int) -> str:
    """Confirmation text: whose PDFs come back, what gets lost, and that the state of today is kept."""
    text = f"Die früheren PDFs von {len(plan.names)} Person(en) kommen zurück:\n{bullet_listing(plan.names)}"
    lost = list(plan.lost)
    if pending_persons:
        lost.append(f"Offene Änderungen in der Werkstatt bei {pending_persons} Person(en)")
    if lost:
        text += "\n\nDabei entfällt:\n" + bullet_listing(lost)
    return text + "\n\nDer jetzige Stand wird vorher gesichert. Rückgängig ist mit Strg+Z möglich.\n\nWiederherstellen?"


class MainWindowScanWorkshopRestoreMixin:
    """Go back to an earlier state of PDFs and exam data from within the Scan-Werkstatt."""

    def _restore_scan_originals(self) -> bool:
        """Button: choose a state, see what happens, restore; True if it was done."""
        session = self._scan_session
        if session is None or self._controller is None or self._scan_auto_running():
            return False
        points = self._controller.restore_points(exam=self._current_exam)
        if not points:
            messagebox.showinfo(
                _TITLE,
                "Für diese Klausur gibt es keinen gesicherten Stand. Er entsteht jedes Mal, wenn du in der Scan-Werkstatt Änderungen übernimmst.\n\n"
                "Sicherungen älterer Korrektor-Versionen enthalten nur die PDFs (im Klausurordner unter .korrektor_originale).",
            )
            return False
        text = "Welcher Stand soll zurückkommen? PDFs und Klausurdaten gehen zusammen zurück."
        if len(points) > _MAX_OFFERED:
            text += f"\n\nGezeigt werden der älteste und die {_MAX_OFFERED - 1} neuesten von {len(points)} Ständen."
        key = choicedialog.askchoice(_TITLE, text, restore_options(points))
        index = next((position for position, point in enumerate(points) if point.key == key), None)
        if index is None:
            return False
        try:
            plan = self._controller.plan_restore(exam=self._current_exam, points=points[index:])
        except RestoreRefused as exc:
            messagebox.showerror(_TITLE, f"{exc}\n\nEs wurde nichts verändert.")
            return False
        if not messagebox.askyesno(_TITLE, restore_question(plan, len(session.changed_pdfs()))):
            return False
        updated = self._controller.restore_immediate(exam=self._current_exam, plan=plan)
        if updated is None:
            return False
        self._show_replaced_scans(updated)
        return True

    def _show_replaced_scans(self, exam: ExamProject) -> None:
        """Show ``exam`` after its PDFs or page counts changed other than by the pending edits (those are gone)."""
        self._current_exam = exam
        self._apply_detail_labels(exam)
        self._new_scan_session_keeping_view()
        self._render_scan_workshop()
