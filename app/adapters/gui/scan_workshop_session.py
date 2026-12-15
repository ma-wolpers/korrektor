"""State and rules of the Scan-Werkstatt (Tk-free, unit-tested).

Page identity: every page is identified by its *original* 1-based page
number within the student's PDF. ``order`` lists those numbers in the new
order; rotation and deletion live in ``edits`` keyed by the original number,
so moving a page never loses its rotation or deletion mark. Positions
(``position``) are 1-based places within ``order``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace

from app.core.domain.models import StudentExam
from app.core.domain.page_geometry import normalize_rotation
from app.core.domain.scan_page_order import NOTE_BLANK
from app.infrastructure.imaging.scan_autocorrect import AutoPagePlan
from app.infrastructure.pdf.page_editing import PageEdit


@dataclass
class PdfEditState:
    """Pending edits of one student's PDF."""

    page_count: int
    order: list[int]
    edits: dict[int, PageEdit] = field(default_factory=dict)

    @classmethod
    def fresh(cls, page_count: int) -> "PdfEditState":
        """Unchanged state: pages 1..page_count in their original order."""
        return cls(page_count=page_count, order=list(range(1, page_count + 1)))

    def edit_for(self, original_page: int) -> PageEdit:
        return self.edits.get(original_page, PageEdit())

    def is_changed(self) -> bool:
        """True if the order differs or any page is rotated/deleted."""
        return self.order != list(range(1, self.page_count + 1)) or any(edit != PageEdit() for edit in self.edits.values())

    def kept_order(self) -> list[int]:
        """Original page numbers that remain, in the new order."""
        return [page for page in self.order if not self.edit_for(page).deleted]

    def page_mapping(self) -> dict[int, int | None]:
        """``{original page: new 1-based page number}``; deleted pages map to ``None``."""
        new_position = {page: index + 1 for index, page in enumerate(self.kept_order())}
        return {page: new_position.get(page) for page in range(1, self.page_count + 1)}


class ScanWorkshopSession:
    """Pending Scan-Werkstatt edits for all students of an exam.

    Students with an appended Auswertungsseite (`stats_report_appended`)
    are locked - by product decision the Werkstatt never moves that marker
    page; it has to be removed first (Auswertung → von der PDF entfernen).
    The crosshair is a fraction of the shown page (start: center) and stays
    where it was set across pages and students until the next click.

    The Auto-Korrektur fills the same pending edits (`apply_auto_plan`) and
    adds review data next to them - ``notes`` (e.g. "unsicher", "leer") and
    ``slot_of`` (Grundseite number per page), both keyed by pdf and
    original page. They are hints for checking, never PDF edits, and go
    away with `discard`.

    Superseiten-Modus (``superpage``): the view overlays every person's page
    at the current position, and every edit applies to all of them. There
    is only one set of edit methods - each works on `_targets()`, which is
    the current page alone, or in the Superseite every unlocked person who
    has that position. Keys/buttons rotate and shift *relative* (each page
    keeps its own fine correction); the fields set an absolute value for all.
    """

    def __init__(self, students: Sequence[StudentExam]) -> None:
        self.pdfs = [student.pdf_filename for student in students]
        self.display_names = {student.pdf_filename: student.display_name for student in students}
        self.locked = {student.pdf_filename for student in students if student.stats_report_appended}
        self.states = {student.pdf_filename: PdfEditState.fresh(student.page_count) for student in students}
        self.student_index = 0
        self.position = 1
        self.crosshair = (0.5, 0.5)
        self.notes: dict[str, dict[int, str]] = {}
        self.slot_of: dict[str, dict[int, int]] = {}
        self.superpage = False

    @property
    def current_pdf(self) -> str:
        return self.pdfs[self.student_index]

    @property
    def current_state(self) -> PdfEditState:
        return self.states[self.current_pdf]

    @property
    def current_original_page(self) -> int:
        """Original page number shown at the current position."""
        return self.current_state.order[self.position - 1]

    @property
    def current_edit(self) -> PageEdit:
        return self.current_state.edit_for(self.current_original_page)

    def is_current_locked(self) -> bool:
        return self.current_pdf in self.locked

    def go_student(self, delta: int) -> bool:
        """Previous/next student (no wrap-around); the position is kept where possible. No function in the Superseite."""
        index = self.student_index + delta
        if self.superpage or not 0 <= index < len(self.pdfs):
            return False
        self.student_index = index
        self.position = min(self.position, len(self.current_state.order))
        return True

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
        """Persons in the Superseite at the current position: unlocked and having that position, in exam order."""
        return [pdf for pdf in self.pdfs if pdf not in self.locked and len(self.states[pdf].order) >= self.position]

    def _targets(self) -> list[str]:
        """PDFs whose page at the current position an edit changes (see the class docstring)."""
        if self.superpage:
            return self.superpage_pdfs()
        return [] if self.is_current_locked() else [self.current_pdf]

    def target_edits(self) -> list[PageEdit]:
        """Edits of the pages an edit would change now (one, or all of the Superseite)."""
        return [self.states[pdf].edit_for(self.states[pdf].order[self.position - 1]) for pdf in self._targets()]

    def target_common(self, value) -> float | None:
        """``value(edit)`` if it is the same for every target page (fields show it), else ``None`` ("verschieden" or no target)."""
        values = {round(value(edit), 6) for edit in self.target_edits()}
        return values.pop() if len(values) == 1 else None

    def move_page(self, delta: int) -> bool:
        """Strg+↑/↓: move the page by ``delta`` places (take out, insert); the view follows the page.

        In the Superseite every person's page moves; refused (nothing
        changes) as soon as one of them does not have the target position.
        """
        targets = self._targets()
        target = self.position + delta
        if not targets or any(not 1 <= target <= len(self.states[pdf].order) for pdf in targets):
            return False
        for pdf in targets:
            order = self.states[pdf].order
            order.insert(target - 1, order.pop(self.position - 1))
        self.position = target
        return True

    def toggle_delete(self) -> bool:
        """Entf: mark/unmark as deleted (stays visible, greyed out, until applied); Superseite: all deleted -> restore all, else delete all."""
        delete = not all(edit.deleted for edit in self.target_edits())
        return self._update_edit(lambda edit: replace(edit, deleted=delete))

    def rotate_by(self, degrees: float) -> bool:
        """Strg+←/→ (fine step) or the ±buttons: add a clockwise rotation."""
        return self._update_edit(lambda edit: replace(edit, rotation_deg=normalize_rotation(edit.rotation_deg + degrees)))

    def rotate_quarter(self, direction: int) -> bool:
        """Shift+←/→: rotate by 90° (``direction`` +1 clockwise, -1 counter-clockwise)."""
        return self.rotate_by(90.0 * direction)

    def set_rotation(self, degrees: float) -> bool:
        """Degree field: set the absolute clockwise rotation of the current page."""
        return self._update_edit(lambda edit: replace(edit, rotation_deg=normalize_rotation(degrees)))

    def shift_by(self, dx_pt: float, dy_pt: float) -> bool:
        """Strg+Shift+Pfeile or the buttons: move the current page's content (points, right/down positive)."""
        return self._update_edit(lambda edit: replace(edit, offset_x_pt=edit.offset_x_pt + dx_pt, offset_y_pt=edit.offset_y_pt + dy_pt))

    def set_offset(self, x_pt: float | None = None, y_pt: float | None = None) -> bool:
        """Shift fields: set the absolute shift of the current page (``None`` keeps that axis)."""
        return self._update_edit(
            lambda edit: replace(
                edit,
                offset_x_pt=edit.offset_x_pt if x_pt is None else x_pt,
                offset_y_pt=edit.offset_y_pt if y_pt is None else y_pt,
            )
        )

    def set_crosshair(self, fraction_x: float, fraction_y: float) -> None:
        """Place the crosshair (fractions of the page, clamped to 0..1)."""
        self.crosshair = (min(max(fraction_x, 0.0), 1.0), min(max(fraction_y, 0.0), 1.0))

    def changed_pdfs(self) -> list[str]:
        """Students with pending edits, in exam order."""
        return [pdf for pdf in self.pdfs if self.states[pdf].is_changed()]

    def discard(self) -> None:
        """Drop every pending edit and the Auto-Korrektur hints (crosshair and position stay)."""
        for pdf, state in self.states.items():
            self.states[pdf] = PdfEditState.fresh(state.page_count)
        self.notes.clear()
        self.slot_of.clear()
        self.position = max(1, min(self.position, self.page_count_shown()))

    def apply_auto_plan(self, plans: Mapping[str, AutoPagePlan]) -> list[str]:
        """Replace the pending edits of the analysed persons by the Auto-Korrektur's suggestion; returns those changed.

        Locked persons and unknown PDFs are skipped (the caller does not
        analyse them anyway). A plan must list every original page exactly
        once - anything else is refused with ``ValueError`` before any state
        changes, so a faulty plan can never lose or duplicate a page.
        """
        for pdf, plan in plans.items():
            if pdf in self.states and sorted(plan.order) != list(range(1, self.states[pdf].page_count + 1)):
                raise ValueError(f"{pdf}: Vorschlag enthält nicht jede Seite genau einmal")
        changed = []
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

    def note_for(self, pdf: str, original_page: int) -> str:
        """Review hint of the Auto-Korrektur for that page ("" if none)."""
        return self.notes.get(pdf, {}).get(original_page, "")

    def _review_pages(self) -> list[tuple[int, int]]:
        """``(student index, position)`` of every page the Auto-Korrektur asks to check, in exam order.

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
        """Apply ``change`` (old `PageEdit` -> new) to the page at the current position of every target; False if none."""
        targets = self._targets()
        for pdf in targets:
            state = self.states[pdf]
            page = state.order[self.position - 1]
            new_edit = change(state.edit_for(page))
            if new_edit == PageEdit():
                state.edits.pop(page, None)
            else:
                state.edits[page] = new_edit
        return bool(targets)
