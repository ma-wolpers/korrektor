"""Scan-Werkstatt session: pages that are not in the person's PDF - gaps and pages from a backup (Tk-free).

Part of `ScanWorkshopSession`; split off by responsibility. A gap says that a
page is missing in the scan. A page from a backup comes back to the end of the
shown person's pages, or a whole backup replaces them. Both are pending edits
with an undo step, and both concern one person, so they refuse in the Superseite.
"""

from __future__ import annotations

from collections.abc import Sequence

from korrektor.adapters.gui.scan_workshop_history import undo_step
from korrektor.infrastructure.pdf.page_editing import PageSource


class ScanSessionPagesMixin:
    """Enter and take out gaps, bring pages of a backup back."""

    @undo_step("Fehlende Seite eintragen")
    def insert_missing(self) -> bool:
        """Einfg: enter a missing page before the shown one; the view then shows the gap.

        Where Grundseiten are known, the gap gets the one that is missing there
        (`_slot_for_gap`). False for a locked person and in the Superseite (it
        would be a gap for everyone).
        """
        if not self.can_change_page_set():
            return False
        gap = self.current_state.insert_gap(self.position)
        slot = self._slot_for_gap(self.current_pdf, self.position - 1)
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
        self.position = 1
        return True

    def _slot_for_gap(self, pdf: str, index: int) -> int | None:
        """The Grundseite missing at ``order[index]``: the last one between its neighbours there that the person does not have."""
        slots = self.slot_of.get(pdf, {})
        order = self.states[pdf].order
        earlier = [self.slot_order.index(slots[page]) for page in order[:index] if page in slots]
        later = [self.slot_order.index(slots[page]) for page in order[index + 1 :] if page in slots]
        between = self.slot_order[(earlier[-1] + 1 if earlier else 0) : (later[0] if later else None)]
        free = [slot for slot in between if slot not in slots.values()]
        return free[-1] if free else None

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
