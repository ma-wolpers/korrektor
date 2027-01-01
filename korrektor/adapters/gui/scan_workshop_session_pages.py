"""Scan-Werkstatt session: pages that are not in the person's PDF - gaps and pages from a backup (Tk-free).

Part of `ScanWorkshopSession`; split off by responsibility. A gap says that a
page is missing in the scan. A page from a backup comes back to the end of the
shown person's pages, or a whole backup replaces them. Both are pending edits
with an undo step, and both concern one person, so they refuse in the Superseite.
"""

from __future__ import annotations

from collections.abc import Sequence

from korrektor.adapters.gui.scan_workshop_history import undo_step
from korrektor.core.domain.scan_page_insert import slot_for_gap
from korrektor.core.domain.scan_page_order import is_exam_place
from korrektor.infrastructure.pdf.page_editing import PageSource


class ScanSessionPagesMixin:
    """Enter and take out gaps, bring pages of a backup back."""

    @undo_step("Fehlende Seite eintragen")
    def insert_missing(self) -> bool:
        """Einfg: enter a missing page before the shown one; the view then shows the gap.

        Where Grundseiten are known, the gap gets the one that is missing there
        (`slot_for_gap`), and before an extra sheet it goes behind the last Grundseite. False for a locked person and in the Superseite (it
        would be a gap for everyone).
        """
        if not self.can_change_page_set():
            return False
        state, slots = self.current_state, self.slot_of.get(self.current_pdf, {})
        if self.slot_order and not is_exam_place(self.current_page, slots):  # shown is an extra sheet: a gap belongs in front of all of them
            self.position = sum(is_exam_place(page, slots) for page in state.order) + 1
        gap = state.insert_gap(self.position)
        slot = slot_for_gap(state.order, slots, self.slot_order, self.position - 1)
        if slot is not None:
            self.slot_of.setdefault(self.current_pdf, {})[gap] = slot
        return True

    def can_change_page_set(self) -> bool:
        """True if gaps and pages of a backup can be entered now: one person is shown and not locked."""
        return not self.superpage and not self.is_current_locked()

    @undo_step("Originalseiten anhängen")
    def append_saved(self, sources: Sequence[PageSource]) -> bool:
        """Append pages of a backup to the shown person; the view shows the first of them. They belong to no Grundseite yet."""
        if not sources or not self.can_change_page_set():
            return False
        self.position = len(self.current_state.order) + 1
        for source in sources:
            self.current_state.add_page(source)
        return True

    @undo_step("Abgabe zurücksetzen")
    def replace_by_saved(self, sources: Sequence[PageSource], missing_pages: Sequence[int]) -> bool:
        """Exchange all pages of the shown person for a backup; what lay on the old pages goes with "Änderungen übernehmen"."""
        if not sources or not self.can_change_page_set():
            return False
        self.current_state.replace_all(sources, missing_pages)
        self.notes.pop(self.current_pdf, None)
        self.slot_of.pop(self.current_pdf, None)
        self.copy_of.pop(self.current_pdf, None)
        self.position = 1
        return True

    def _remove_shown_gaps(self) -> bool:
        """Take out the gap(s) at the shown position (single page: of this person, Superseite: of everyone)."""
        if not self.superpage and self.is_current_locked():
            return False
        pdfs = self.superpage_pdfs() if self.superpage else [self.current_pdf]
        for pdf in pdfs:
            gap = self.states[pdf].order[self.position - 1]
            self.states[pdf].remove_gap(gap)
            self.slot_of.get(pdf, {}).pop(gap, None)
        self.position = max(1, min(self.position, self.page_count_shown()))
        return bool(pdfs)
