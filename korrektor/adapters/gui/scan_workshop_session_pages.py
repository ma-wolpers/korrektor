"""Scan-Werkstatt session: pages that are not in the person's PDF - gaps, pages from a backup or from another person (Tk-free).

Part of `ScanWorkshopSession`; split off by responsibility. A gap says that a
page is missing in the scan. A page from a backup comes back to the end of the
shown person's pages, or a whole backup replaces them. A page that the scan was split
to the wrong person for goes over to the right one, or changes places with theirs (`hand_over`).
All are pending edits with an undo step, and start from one shown person, so they refuse in the Superseite.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

from korrektor.adapters.gui.scan_workshop_history import undo_step
from korrektor.adapters.gui.scan_workshop_state import real_pages
from korrektor.core.domain.scan_page_insert import reassign_page, slot_for_gap
from korrektor.core.domain.scan_page_order import MissingPage, PageKey, is_exam_place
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

    def can_hand_over(self) -> bool:
        """True if the shown page can go to another person: a real page, and not the only one (a PDF without pages cannot be written)."""
        return self.can_change_page_set() and not self.shows_missing_page() and len(self._kept_pages(self.current_pdf)) > 1

    def _kept_pages(self, pdf: str) -> list[int]:
        """Real pages of a person that are not marked as deleted."""
        return real_pages(self.states[pdf].kept_order())

    def hand_over_targets(self) -> list[str]:
        """PDFs of everyone the shown page could go to, in exam order."""
        return [pdf for pdf in self.pdfs if pdf != self.current_pdf and pdf not in self.locked]

    def rival_page(self, target: str) -> PageKey | None:
        """What stands in Abgabe ``target`` where the shown page belongs: the same Grundseite, before an Auto-Justierung the same position.

        A page or a gap; ``None`` if nothing is there, or if the shown page is an extra sheet.
        """
        order, slots = self.states[target].order, self.slot_of.get(target, {})
        if not self.slot_order:
            return order[self.position - 1] if self.position <= len(order) else None
        slot = self.slot_at(self.current_pdf, self.current_page)
        return None if slot is None else next((page for page, own in slots.items() if own == slot), None)

    @undo_step("Seite einer anderen Abgabe zuordnen")
    def hand_over(self, target: str, *, swap: bool = False) -> int | None:
        """Give the shown page to the person with PDF ``target``; the view stays with the shown person.

        It goes to the place where it belongs (`rival_page`) if that is free or a gap, otherwise
        behind all other pages of that person. With ``swap`` both pages change places. Rotation and shift go along. Where the page was, a gap
        stays if it was a Grundseite; otherwise the later pages move up, as if it had never been there.

        Returns:
            The 1-based position the page has there now, ``None`` if nothing was done.
        """
        if not self.can_hand_over() or target not in self.hand_over_targets():
            return None
        source, page, rival, slot = self.current_pdf, self.current_page, self.rival_page(target), self.slot_at(self.current_pdf, self.current_page)
        taken = rival is not None and not isinstance(rival, MissingPage)
        arriving = self._carry(source, page, target)
        here, there = self.states[source], self.states[target]
        if swap and taken:
            returning = self._carry(target, rival, source)
            here.order[here.order.index(page)], there.order[there.order.index(rival)] = returning, arriving
            self._exchange_slot(source, page, returning)
            self._exchange_slot(target, rival, arriving)
        else:
            if slot is None:
                here.order.remove(page)
            else:
                gap = here.new_gap()
                here.order[here.order.index(page)] = gap
                self._exchange_slot(source, page, gap)
            there.order.append(arriving)
            if slot is not None and not taken:
                there.order, self.slot_of[target], rival = reassign_page(
                    there.order, self.slot_of.get(target, {}), self.slot_order, arriving, slot, gap=there.new_gap()
                )
            elif isinstance(rival, MissingPage):  # before an Auto-Justierung: the gap at the same position
                there.order.pop()
                there.order[there.order.index(rival)] = arriving
            if isinstance(rival, MissingPage):
                there.edits.pop(rival, None)
        self.position = max(1, min(self.position, len(here.order)))
        return there.order.index(arriving) + 1

    def _carry(self, source: str, page: int, target: str) -> int:
        """The number ``page`` of ``source`` has in Abgabe ``target``; its edit goes along, its hints stay behind.

        A page that comes back to its own PDF gets its own number again, so going there and back is no change.
        """
        origin, state = self.source_of(source, page), self.states[target]
        if origin.path == self.folder / target:
            number = origin.page_number
        else:
            number = state.new_number(origin)
        edit = self.states[source].edits.pop(page, None)
        if edit is not None:
            self._set_edit(target, number, replace(edit, deleted=False))
        for hints in (self.notes, self.copy_of):
            hints.get(source, {}).pop(page, None)
        return number

    def _exchange_slot(self, pdf: str, old: PageKey, new: PageKey) -> None:
        """``new`` is the Grundseite ``old`` was, if any."""
        slots = self.slot_of.get(pdf, {})
        if old in slots:
            slots[new] = slots.pop(old)

    def source_of(self, pdf: str, page: int) -> PageSource:
        """File and page number where a page of that person lies now."""
        return self.states[pdf].added.get(page) or PageSource(self.folder / pdf, page)

    def owner_name(self, pdf: str, page: PageKey) -> str:
        """Name of the person whose PDF a handed over page still lies in, "" for every other page."""
        origin = self.states[pdf].added.get(page)
        owner = next((other for other in self.pdfs if origin is not None and origin.path == self.folder / other), None)
        return "" if owner is None else self.display_names[owner]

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
