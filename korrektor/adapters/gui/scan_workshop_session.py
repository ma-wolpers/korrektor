"""State and rules of the Scan-Werkstatt (Tk-free, unit-tested).

The page model of one PDF (order, gaps for pages missing in the scan, edits) is
`scan_workshop_state.PdfEditState`; this module adds what spans persons:
navigation, Grundseiten and the Superseite. Positions (``position``) are
1-based places within ``order`` - with the gaps, a page of the exam sits at the
same position for everyone.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Literal

from korrektor.adapters.gui.scan_workshop_history import undo_step
from korrektor.adapters.gui.scan_workshop_state import PdfEditState, real_pages
from korrektor.adapters.undo import UndoHistory
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_geometry import normalize_rotation
from korrektor.core.domain.scan_page_order import NOTE_BLANK, MissingPage, PageKey, move_slot, place_slot_page
from korrektor.infrastructure.imaging.scan_auto_adjust import AutoPagePlan
from korrektor.infrastructure.pdf.page_editing import PageEdit

_FIELD_DIGITS = 6
"""Rounding after adding a field's difference, so the shown page gets the typed value without float dust."""

STATS_PAGE_LOCK = "Auswertungsseite zuerst entfernen (Auswertung → von der PDF entfernen)"
"""Lock reason of a person with an appended Auswertungsseite."""

MoveProblem = Literal["no_target", "mixed_slots"]
"""Why `ScanWorkshopSession.move_page` refuses: no such position (for everyone), or different Grundseiten in the Superseite."""


class ScanWorkshopSession:
    """Pending Scan-Werkstatt edits for all students of an exam.

    Students with an appended Auswertungsseite (`stats_report_appended`)
    are locked - by product decision the Werkstatt never moves that marker
    page; it has to be removed first (Auswertung → von der PDF entfernen).
    The caller can lock more persons (``blocked``: PDFs that do not fit the exam
    data). ``locked`` names the reason per PDF, for the user.
    The crosshair is a fraction of the shown page (start: center) and stays
    where it was set across pages and students until the next click.

    The Auto-Justierung fills the same pending edits (`apply_auto_plan`) and
    adds review data next to them - ``notes`` (e.g. "unsicher", "leer") and
    ``slot_of`` (which Grundseite a page is), both keyed by pdf and
    original page. They are never PDF edits and go away with `discard`.

    Grundseiten: ``slot_of`` holds a fixed id per Grundseite, ``slot_order``
    the ids in their current order. The *number* shown to the user is the
    place in that order (`slot_number`), never stored - so moving a
    Grundseite renumbers all of them by itself. Every edit of a page that
    is a Grundseite applies to that Grundseite of every unlocked person.

    Superseiten-Modus (``superpage``): the view overlays every person's page
    at the current position, and every edit applies to all of them. There
    is only one set of edit methods - each works on `_targets()`: the
    current page with its Grundseiten group, or in the Superseite the page
    of every unlocked person who has that position. Keys/buttons rotate and
    shift *relative* (each page keeps its own fine correction). The fields
    set the shown page to the typed value and move its group along by the
    same difference; in the Superseite they set an absolute value for all.

    Missing pages: a gap (`MissingPage`) is moved, given to a Grundseite and
    dropped with a deleted Grundseite like a page, but there is nothing to turn
    or shift on it. `insert_missing` enters one, Entf on it takes it out again,
    giving a page to its Grundseite fills it (`assign_slot`).

    Undo: every editing method is an `undo_step`, recorded in ``history``. A new
    editing method needs that decorator, or Strg+Z would skip it.
    GRENZE: The steps end with the session. After "Änderungen übernehmen" the
    pages have new numbers, so only the whole apply can be undone (app-wide history).
    """

    def __init__(self, students: Sequence[StudentExam], blocked: Mapping[str, str] | None = None) -> None:
        self.pdfs = [student.pdf_filename for student in students]
        self.display_names = {student.pdf_filename: student.display_name for student in students}
        self.locked = {student.pdf_filename: STATS_PAGE_LOCK for student in students if student.stats_report_appended} | dict(blocked or {})
        self.states = {student.pdf_filename: PdfEditState.for_student(student) for student in students}
        self.student_index = 0
        self.position = 1
        self.crosshair = (0.5, 0.5)
        self.notes: dict[str, dict[PageKey, str]] = {}
        self.slot_of: dict[str, dict[PageKey, int]] = {}
        self.slot_order: list[int] = []
        self.superpage = False
        self.history = UndoHistory()

    @property
    def current_pdf(self) -> str:
        return self.pdfs[self.student_index]

    @property
    def current_state(self) -> PdfEditState:
        return self.states[self.current_pdf]

    @property
    def current_page(self) -> PageKey:
        """What is shown at the current position: an original page number, or a gap."""
        return self.current_state.order[self.position - 1]

    def shows_missing_page(self) -> bool:
        """True if the shown position (Superseite: of everyone) has no page in the scan."""
        if self.superpage:
            return not self.superpage_pages()
        return isinstance(self.current_page, MissingPage)

    @property
    def current_edit(self) -> PageEdit:
        return self.current_state.edit_for(self.current_page)

    def is_current_locked(self) -> bool:
        return self.current_pdf in self.locked

    def lock_lines(self) -> list[str]:
        """``"Anna: <reason>"`` for every locked person, in exam order."""
        return [f"{self.display_names[pdf]}: {self.locked[pdf]}" for pdf in self.pdfs if pdf in self.locked]

    def go_student(self, delta: int) -> bool:
        """Previous/next student (no wrap-around); the position is kept where possible. No function in the Superseite."""
        index = self.student_index + delta
        if self.superpage or not 0 <= index < len(self.pdfs):
            return False
        self.student_index = index
        self.position = min(self.position, len(self.current_state.order))
        return True

    def show(self, pdf: str, original_page: int) -> None:
        """Show an original page of a person (single page); a page beyond the PDF shows its last one."""
        self.set_superpage(False)
        self.student_index = self.pdfs.index(pdf)
        order = self.current_state.order
        self.position = order.index(original_page) + 1 if original_page in order else len(order)

    def page_count_shown(self) -> int:
        """Positions the view can show: the current PDF's pages, in the Superseite the longest unlocked PDF."""
        if self.superpage:
            return max((len(self.states[pdf].order) for pdf in self.pdfs if pdf not in self.locked), default=0)
        return len(self.current_state.order)

    def go_page(self, delta: int) -> bool:
        """Previous/next position (no wrap-around)."""
        position = self.position + delta
        if not 1 <= position <= self.page_count_shown():
            return False
        self.position = position
        return True

    def set_superpage(self, on: bool) -> bool:
        """Switch the Superseiten-Modus; False (nothing changed) if no unlocked person exists.

        Leaving it puts the position back into the current person's range.
        """
        if on and not any(pdf not in self.locked for pdf in self.pdfs):
            return False
        self.superpage = on
        self.position = max(1, min(self.position, self.page_count_shown()))
        return True

    def superpage_pdfs(self) -> list[str]:
        """Persons with something (page or gap) at the current position: unlocked, in exam order."""
        return [pdf for pdf in self.pdfs if pdf not in self.locked and len(self.states[pdf].order) >= self.position]

    def superpage_pages(self, position: int | None = None) -> list[tuple[str, int]]:
        """``(pdf, original page)`` of everyone unlocked with a real page at ``position`` (default: the current one)."""
        index = (self.position if position is None else position) - 1
        at_position = [(pdf, self.states[pdf].order[index : index + 1]) for pdf in self.pdfs if pdf not in self.locked]
        return [(pdf, page) for pdf, found in at_position for page in real_pages(found)]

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

        Only the assignment changes - order, rotation and shift stay as they
        are - and the page's review note goes, because a person decided. A
        person has each Grundseite at most once, so another page of the same
        person that was ``slot`` becomes "keine". If a gap was ``slot`` (e.g.
        before a Nachscan), the page moves there and the gap disappears.

        Returns:
            The original page number that lost ``slot``, or the gap that was filled, else ``None``.
        """
        if not self.can_assign_slot():
            return None
        page = self.current_page
        slots = self.slot_of.setdefault(self.current_pdf, {})
        displaced = next((other for other, own in slots.items() if own == slot and other != page), None)
        if displaced is not None:
            del slots[displaced]
        if isinstance(displaced, MissingPage):
            self.current_state.fill_gap(displaced, page)
            self.position = self.current_state.order.index(page) + 1
        if slot is None:
            slots.pop(page, None)
        else:
            slots[page] = slot
        self.notes.get(self.current_pdf, {}).pop(page, None)
        return displaced

    def _slot_pages(self, slot: int) -> list[tuple[str, PageKey]]:
        """``(pdf, page or gap)`` of a Grundseite for every unlocked person who has one for it, in exam order."""
        return [(pdf, page) for pdf in self.pdfs if pdf not in self.locked for page, own in self.slot_of.get(pdf, {}).items() if own == slot]

    def _group(self) -> list[tuple[str, PageKey]]:
        """``(pdf, page or gap)`` that belong together now: the Superseite, the shown Grundseite of everyone, or the shown page alone.

        Empty for a locked person and on a gap (what is not there cannot be edited).
        """
        if self.superpage:
            return [(pdf, self.states[pdf].order[self.position - 1]) for pdf in self.superpage_pdfs()]
        if self.is_current_locked() or self.shows_missing_page():
            return []
        slot = self.slot_at(self.current_pdf, self.current_page)
        return [(self.current_pdf, self.current_page)] if slot is None else self._slot_pages(slot)

    def _targets(self) -> list[tuple[str, int]]:
        """``(pdf, original page)`` of every real page an edit changes (see the class docstring): `_group` without the gaps."""
        return [(pdf, page) for pdf, page in self._group() if not isinstance(page, MissingPage)]

    def target_edits(self) -> list[PageEdit]:
        """Edits of the pages an edit would change now (one, a Grundseite of everyone, or all of the Superseite)."""
        return [self.states[pdf].edit_for(page) for pdf, page in self._targets()]

    def target_common(self, value) -> float | None:
        """``value(edit)`` if it is the same for every target page (fields show it), else ``None`` ("verschieden" or no target)."""
        values = {round(value(edit), 6) for edit in self.target_edits()}
        return values.pop() if len(values) == 1 else None

    def move_problem(self, delta: int) -> MoveProblem | None:
        """Why `move_page` would refuse now; ``None`` if it moves (or if the person is locked, which the view explains)."""
        return self._plan_move(delta)[1]

    def _plan_move(self, delta: int) -> tuple[tuple[int, int] | None, MoveProblem | None]:
        """``((slot, neighbour slot), None)`` if a whole Grundseite moves, ``(None, None)`` for a move by position, else the problem.

        A Grundseite moves for everyone only past another Grundseite. Past a
        page that is none (Zusatzblatt) just the shown page(s) change
        places, because the order of the Grundseiten stays the same. In the
        Superseite the pages at one position may be different Grundseiten
        (someone lacks a page); there is no single right move then.
        """
        target = self.position + delta
        pdfs = self.superpage_pdfs() if self.superpage else [self.current_pdf]
        reaching = [pdf for pdf in pdfs if 1 <= target <= len(self.states[pdf].order)]
        here = {self.slot_at(pdf, self.states[pdf].order[self.position - 1]) for pdf in pdfs}
        there = {self.slot_at(pdf, self.states[pdf].order[target - 1]) for pdf in reaching}
        if not reaching:
            return None, "no_target"
        if here == {None} or there == {None}:
            return None, None if len(reaching) == len(pdfs) else "no_target"
        if len(here) > 1 or len(there) > 1:
            return None, "mixed_slots"
        return (here.pop(), there.pop()), None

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

    @undo_step("Löschen/Wiederherstellen")
    def toggle_delete(self) -> bool:
        """Entf: mark/unmark as deleted (stays visible, greyed out, until applied); several pages: all deleted -> restore all, else delete all.

        Gaps of a deleted Grundseite (or Superseite position) are marked along: a
        page that no longer exists for the others is not missing either. Where
        only a gap is shown, Entf takes it out.
        """
        if self.shows_missing_page():
            return self._remove_shown_gaps()
        delete = not all(edit.deleted for edit in self.target_edits())
        group = self._group()
        for pdf, page in group:
            self._set_edit(pdf, page, replace(self.states[pdf].edit_for(page), deleted=delete))
        return bool(group)

    @undo_step("Fehlende Seite eintragen")
    def insert_missing(self) -> bool:
        """Einfg: enter a missing page before the shown one; the view then shows the gap.

        Where Grundseiten are known, the gap gets the one that is missing there
        (`_slot_for_gap`). False for a locked person and in the Superseite (it
        would be a gap for everyone).
        """
        if self.superpage or self.is_current_locked():
            return False
        gap = self.current_state.insert_gap(self.position)
        slot = self._slot_for_gap(self.current_pdf, self.position - 1)
        if slot is not None:
            self.slot_of.setdefault(self.current_pdf, {})[gap] = slot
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

    @undo_step("Drehung")
    def rotate_by(self, degrees: float) -> bool:
        """Strg+←/→ (fine step) or the ±buttons: add a clockwise rotation."""
        return self._update_edit(lambda edit: replace(edit, rotation_deg=normalize_rotation(edit.rotation_deg + degrees)))

    def rotate_quarter(self, direction: int) -> bool:
        """Shift+←/→: rotate by 90° (``direction`` +1 clockwise, -1 counter-clockwise)."""
        return self.rotate_by(90.0 * direction)

    @undo_step("Drehung")
    def set_rotation(self, degrees: float) -> bool:
        """Degree field: the shown page gets exactly ``degrees``, its Grundseiten group turns along by the difference (Superseite: absolute for all)."""
        if self.superpage:
            return self._update_edit(lambda edit: replace(edit, rotation_deg=normalize_rotation(degrees)))
        difference = degrees - self.current_edit.rotation_deg
        return self._update_edit(lambda edit: replace(edit, rotation_deg=round(normalize_rotation(edit.rotation_deg + difference), _FIELD_DIGITS)))

    @undo_step("Verschiebung")
    def shift_by(self, dx_pt: float, dy_pt: float) -> bool:
        """Strg+Shift+Pfeile or the buttons: move the current page's content (points, right/down positive)."""
        return self._update_edit(lambda edit: replace(edit, offset_x_pt=edit.offset_x_pt + dx_pt, offset_y_pt=edit.offset_y_pt + dy_pt))

    @undo_step("Verschiebung")
    def set_offset(self, x_pt: float | None = None, y_pt: float | None = None) -> bool:
        """Shift fields: like `set_rotation` for the shift in points (``None`` keeps that axis)."""
        if self.superpage:
            return self._update_edit(
                lambda edit: replace(
                    edit,
                    offset_x_pt=edit.offset_x_pt if x_pt is None else x_pt,
                    offset_y_pt=edit.offset_y_pt if y_pt is None else y_pt,
                )
            )
        shown = self.current_edit
        dx = 0.0 if x_pt is None else x_pt - shown.offset_x_pt
        dy = 0.0 if y_pt is None else y_pt - shown.offset_y_pt
        return self._update_edit(
            lambda edit: replace(
                edit, offset_x_pt=round(edit.offset_x_pt + dx, _FIELD_DIGITS), offset_y_pt=round(edit.offset_y_pt + dy, _FIELD_DIGITS)
            )
        )

    @undo_step("Urposition")
    def reset_position(self) -> bool:
        """Alt+0 "Urposition": rotation and shift back to zero, i.e. the page as it lies in the saved PDF; order and deletion stay."""
        return self._update_edit(lambda edit: PageEdit(deleted=edit.deleted))

    def set_crosshair(self, fraction_x: float, fraction_y: float) -> None:
        """Place the crosshair (fractions of the page, clamped to 0..1)."""
        self.crosshair = (min(max(fraction_x, 0.0), 1.0), min(max(fraction_y, 0.0), 1.0))

    def changed_pdfs(self) -> list[str]:
        """Students with pending edits, in exam order."""
        return [pdf for pdf in self.pdfs if self.states[pdf].is_changed()]

    @undo_step("Verwerfen")
    def discard(self) -> None:
        """Drop every pending edit and the Auto-Justierung hints (crosshair and position stay)."""
        for pdf, state in self.states.items():
            self.states[pdf] = state.unchanged()
        self.notes.clear()
        self.slot_of.clear()
        self.slot_order = []
        self.position = max(1, min(self.position, self.page_count_shown()))

    @undo_step("Auto-Justierung")
    def apply_auto_plan(self, plans: Mapping[str, AutoPagePlan], slot_count: int) -> list[str]:
        """Replace the pending edits of the analysed persons by the Auto-Justierung's suggestion; returns those changed.

        Locked persons and unknown PDFs are skipped (the caller does not
        analyse them anyway). A plan must list every original page exactly
        once (gaps come in addition) - anything else is refused with ``ValueError`` before any state
        changes, so a faulty plan can never lose or duplicate a page.
        The plan's Grundseiten numbers 1..``slot_count`` become the fixed ids.
        """
        for pdf, plan in plans.items():
            if pdf in self.states and sorted(real_pages(plan.order)) != list(range(1, self.states[pdf].page_count + 1)):
                raise ValueError(f"{self.display_names[pdf]}: Die PDF hat jetzt eine andere Seitenzahl als beim Öffnen der Scan-Werkstatt.")
        changed = []
        self.slot_order = list(range(1, slot_count + 1))
        for pdf, plan in plans.items():
            if pdf not in self.states or pdf in self.locked:
                continue
            state = self.states[pdf]
            state.order = list(plan.order)
            state.edits = {page: edit for page, edit in plan.edits.items() if edit != PageEdit()}
            self.notes[pdf] = dict(plan.notes)
            self.slot_of[pdf] = dict(plan.slot_of)
            changed.append(pdf)
        self.position = max(1, min(self.position, self.page_count_shown()))
        return changed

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

    def note_for(self, pdf: str, original_page: PageKey) -> str:
        """Review hint of the Auto-Justierung for that page ("" if none)."""
        return self.notes.get(pdf, {}).get(original_page, "")

    def _review_pages(self) -> list[tuple[int, int]]:
        """``(student index, position)`` of every page the Auto-Justierung asks to check, in exam order.

        Every hint counts except a plain white page ("leer"): that one is
        already shown as deleted and needs no extra look.
        """
        found = []
        for index, pdf in enumerate(self.pdfs):
            notes = self.notes.get(pdf, {})
            for position, original in enumerate(self.states[pdf].order, start=1):
                if notes.get(original, NOTE_BLANK) != NOTE_BLANK:
                    found.append((index, position))
        return found

    def review_count(self) -> int:
        """Number of pages to check (see `_review_pages`)."""
        return len(self._review_pages())

    def go_first_review(self) -> bool:
        """Show the first page to check; False (view unchanged) if there is none."""
        pages = self._review_pages()
        if not pages:
            return False
        self.student_index, self.position = pages[0]
        return True

    def _update_edit(self, change) -> bool:
        """Apply ``change`` (old `PageEdit` -> new) to every page of `_targets`; False if there is none."""
        targets = self._targets()
        for pdf, page in targets:
            self._set_edit(pdf, page, change(self.states[pdf].edit_for(page)))
        return bool(targets)

    def _set_edit(self, pdf: str, page: PageKey, edit: PageEdit) -> None:
        """Store ``edit``; an empty one is not kept, so "changed" stays exact."""
        if edit == PageEdit():
            self.states[pdf].edits.pop(page, None)
        else:
            self.states[pdf].edits[page] = edit
