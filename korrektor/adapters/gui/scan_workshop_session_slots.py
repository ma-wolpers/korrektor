"""Scan-Werkstatt session: which page is which Grundseite, and the order that follows from it (Tk-free).

Part of `ScanWorkshopSession`; split off by responsibility. Once an Auto-Justierung has
found the Grundseiten, they and the gaps stand in front, all other pages behind them
(`scan_page_order.grundseiten_first`), so a place is the same page of the exam for
everyone. Every method here keeps that order.
"""

from __future__ import annotations

from typing import Literal

from korrektor.adapters.gui.scan_workshop_history import undo_step
from korrektor.core.domain.scan_page_insert import reassign_page
from korrektor.core.domain.scan_page_order import MissingPage, PageKey, is_exam_place, move_slot, place_slot_page

MoveProblem = Literal["no_target", "mixed_slots", "extra_behind"]
"""Why `move_page` refuses: no such position (for everyone), different Grundseiten in the Superseite, or an extra sheet
would change places with a page of the exam."""


class ScanSessionSlotsMixin:
    """Assign pages to Grundseiten and move pages."""

    def slot_at(self, pdf: str, original_page: PageKey) -> int | None:
        """Id of the Grundseite that page is, ``None`` if it is none (or no Auto-Justierung ran)."""
        return self.slot_of.get(pdf, {}).get(original_page)

    def slot_number(self, pdf: str, original_page: PageKey) -> int | None:
        """Number shown for that page ("GS k"): the 1-based place of its Grundseite in ``slot_order``."""
        slot = self.slot_at(pdf, original_page)
        return None if slot is None else self.slot_order.index(slot) + 1

    def can_assign_slot(self) -> bool:
        """True if the shown page can be given to a Grundseite: single page, person not locked, Grundseiten known."""
        return bool(self.slot_order) and not self.superpage and not self.is_current_locked()

    @undo_step("Grundseite zuordnen")
    def assign_slot(self, slot: int | None) -> PageKey | None:
        """Say which Grundseite the shown page is (``None`` = keine): from then on it is edited with that group, or alone.

        The page goes to the place of its Grundseite, or behind the Grundseiten, and
        the view follows it. Nothing else moves: where it was, a gap stays, and a gap it
        fills disappears (`reassign_page`). A person has each Grundseite at most once, so
        another page of the same person that was ``slot`` becomes "keine". Rotation and
        shift stay, and the page's review note goes, because a person decided.

        Returns:
            The original page number that lost ``slot``, or the gap that was filled, else ``None``.
        """
        if not self.can_assign_slot():
            return None
        page, pdf, state = self.current_page, self.current_pdf, self.current_state
        self.notes.get(pdf, {}).pop(page, None)
        if slot == self.slot_at(pdf, page):
            return None
        state.order, self.slot_of[pdf], displaced = reassign_page(
            state.order, self.slot_of.get(pdf, {}), self.slot_order, page, slot, gap=state.new_gap()
        )
        if isinstance(displaced, MissingPage):
            state.edits.pop(displaced, None)
        self.position = state.order.index(page) + 1
        return displaced

    def _slot_pages(self, slot: int) -> list[tuple[str, PageKey]]:
        """``(pdf, page or gap)`` of a Grundseite for every unlocked person who has one for it, in exam order."""
        return [(pdf, page) for pdf in self.pdfs if pdf not in self.locked for page, own in self.slot_of.get(pdf, {}).items() if own == slot]

    def move_problem(self, delta: int) -> MoveProblem | None:
        """Why `move_page` would refuse now; ``None`` if it moves (or if the person is locked, which the view explains)."""
        return self._plan_move(delta)[1]

    def _plan_move(self, delta: int) -> tuple[tuple[int, int] | None, MoveProblem | None]:
        """``((slot, neighbour slot), None)`` if a whole Grundseite moves, ``(None, None)`` for a move by position, else the problem.

        A Grundseite moves for everyone, past another Grundseite. Extra sheets change
        places only among themselves, for the shown page(s): the exam pages stand in
        front of them ("extra_behind"). In the Superseite the pages at one position may be
        different Grundseiten (someone lacks a page); there is no single right move then.
        """
        target = self.position + delta
        pdfs = self.superpage_pdfs() if self.superpage else [self.current_pdf]
        reaching = [pdf for pdf in pdfs if 1 <= target <= len(self.states[pdf].order)]
        here = {self.slot_at(pdf, self.states[pdf].order[self.position - 1]) for pdf in pdfs}
        there = {self.slot_at(pdf, self.states[pdf].order[target - 1]) for pdf in reaching}
        if not reaching:
            return None, "no_target"
        if self.slot_order and any(self._is_exam_place(pdf, self.position) != self._is_exam_place(pdf, target) for pdf in reaching):
            return None, "extra_behind"
        if here == {None} or there == {None}:
            return None, None if len(reaching) == len(pdfs) else "no_target"
        if len(here) > 1 or len(there) > 1:
            return None, "mixed_slots"
        return (here.pop(), there.pop()), None

    def _is_exam_place(self, pdf: str, position: int) -> bool:
        """Whether a Grundseite or a gap stands at ``position`` of that person."""
        return is_exam_place(self.states[pdf].order[position - 1], self.slot_of.get(pdf, {}))

    @undo_step("Umsortieren")
    def move_page(self, delta: int) -> bool:
        """Strg+↑/↓: move the page by ``delta`` places; the view follows the page.

        Moving a Grundseite past another one moves it for every unlocked
        person and renumbers the Grundseiten (`move_slot`,
        `place_slot_page`); any other move changes only the shown page(s).
        False (nothing changed) for a locked person or if `move_problem` names a reason.
        """
        slots, problem = self._plan_move(delta)
        if problem is not None or (not self.superpage and self.is_current_locked()):
            return False
        target = self.position + delta
        if slots is None:
            for pdf in self.superpage_pdfs() if self.superpage else [self.current_pdf]:
                order = self.states[pdf].order
                order.insert(target - 1, order.pop(self.position - 1))
            self.position = target
            return True
        shown = self.current_page if not self.superpage else None
        self.slot_order = move_slot(self.slot_order, *slots, after=delta > 0)
        for pdf, page in self._slot_pages(slots[0]):
            state = self.states[pdf]
            state.order = place_slot_page(state.order, self.slot_of[pdf], self.slot_order, page, after=delta > 0)
        self.position = target if shown is None else self.current_state.order.index(shown) + 1
        return True

    def carry_slots_from(self, applied: "ScanWorkshopSession") -> None:
        """Take over the Grundseiten of a session whose edits were just written to the PDFs.

        The written files hold exactly the kept pages and gaps in their new order,
        so both orders match entry by entry. The review notes are not taken over: with
        "Änderungen übernehmen" they count as checked.
        """
        self.slot_order = list(applied.slot_order)
        for pdf, slots in applied.slot_of.items():
            kept = applied.states[pdf].kept_order()
            self.slot_of[pdf] = {new: slots[old] for old, new in zip(kept, self.states[pdf].order) if old in slots}
