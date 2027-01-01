"""Zuschnitt navigation dropdowns: "Abgabe" and "Seite" in Schritt 1 and Schritt 2.

Schritt 1 (Superseiten) keeps its state in ``_reading_student_cursor`` and
``_reading_page`` (1-based like everywhere outside PyMuPDF). Schritt 2 (Einzelseiten)
walks ``_extra_sequence`` (``[(student_index, page)]``, sorted by student, then page)
with ``_extra_cursor``. The dropdowns (``NavDropdown``) only show that state; their
keys are stable identities - ``student_id``, the 1-based page number, and in Schritt 2
``(student_id, page)`` - never list positions or label text. Each pick moves the
cursor through the same functions as the buttons and arrow keys; ``NavDropdown`` hands
the keyboard focus back to the window (a focused combobox counts as an input field and
would swallow ←/→).

Both steps move like the Korrektur and the Scan-Werkstatt: ←/→, ◄/► and the
"Abgabe" pick change the Abgabe and keep the page (`cursor_for_student`), Strg+←/→
skips Abgaben without exactly this page (`cursor_for_student_step`), ↑/↓ turn the
pages (Schritt 2: all pages one after another). Schritt 1 is handed to the same
rules as a gapless walk (`_reading_walk`); with its Superseite on, ←/→ do nothing
but say so.
"""

from __future__ import annotations

import bisect
from collections.abc import Hashable

from korrektor.adapters.gui.nav_dropdown import NavDropdown
from korrektor.adapters.gui.page_origin_texts import with_sign
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_origin import new_places

from bw_gui.runtime import ui, widgets


def cursor_after_resequence(sequence: list[tuple[int, int]], target: tuple[int, int] | None) -> int:
    """Cursor for ``target`` in a rebuilt Schritt-2 walk.

    Rule: the same ``(student_index, page)`` if it is still in the walk, otherwise the
    next entry after it (walk order), otherwise the first entry. ``sequence`` must be
    sorted (``_build_extra_sequence`` yields student by student, pages ascending) and
    non-empty.

    Example: walk ``[(0, 2), (1, 1), (1, 3)]``, old target ``(1, 2)`` -> cursor 2 (``(1, 3)``).
    """
    if target is None:
        return 0
    if target in sequence:
        return sequence.index(target)
    position = bisect.bisect_right(sequence, target)
    return position if position < len(sequence) else 0


def cursor_for_student(sequence: list[tuple[int, int]], student_index: int, page: int) -> int | None:
    """Cursor of ``student_index``'s walk entry that best matches ``page``.

    Rule (←/→ and the "Abgabe" dropdown in Schritt 2): the same page if the person has
    it in the walk, otherwise their highest page below it, otherwise their first page.
    ``None`` if the person has no entry in the walk at all.

    Example: Anna's walk pages ``[1, 2]``, page 3 -> Anna's page 2; pages ``[4, 5]``,
    page 3 -> page 4.
    """
    entries = [(cursor, entry_page) for cursor, (index, entry_page) in enumerate(sequence) if index == student_index]
    if not entries:
        return None
    below = [cursor for cursor, entry_page in entries if entry_page <= page]
    return below[-1] if below else entries[0][0]


def cursor_for_student_step(sequence: list[tuple[int, int]], cursor: int, delta: int, *, exact: bool) -> int | None:
    """Cursor after a person step from walk entry ``cursor`` (``delta`` = -1 previous, +1 next).

    Persons are taken in walk order (= exam order, as in the dropdown) and the step
    wraps around. ``exact=False`` (←/→): the neighbouring person, page chosen by
    `cursor_for_student`. ``exact=True`` (Strg+←/→): persons without exactly this page
    in the walk are skipped. ``None`` if no other person qualifies (only the current
    one has entries, or with ``exact`` only the current one has the page) - the caller
    then stays put and, for ``exact``, says why.
    """
    student_index, page = sequence[cursor]
    students = list(dict.fromkeys(index for index, _page in sequence))
    position = students.index(student_index)
    for step in range(1, len(students)):
        candidate = students[(position + delta * step) % len(students)]
        if not exact:
            return cursor_for_student(sequence, candidate, page)
        if (candidate, page) in sequence:
            return sequence.index((candidate, page))
    return None


class MainWindowZuschnittNavigationMixin:
    """Dropdowns for submission and page in both Zuschnitt steps."""

    # -- both steps -----------------------------------------------------------------

    def _build_zuschnitt_nav(self, parent: widgets.Frame, on_student_pick, on_page_pick) -> tuple[NavDropdown, NavDropdown]:
        """One toolbar layout for both steps: "▲ Seite  Seite ▼  Abgabe ◄ [dropdown] ►  Seite [dropdown]".

        Every button runs the same move as its key (`_change_zuschnitt_page` for ↑/↓,
        `_change_zuschnitt_abgabe` for ←/→), which picks the active step itself.
        Returns ``(student_dropdown, page_dropdown)`` for the caller's step.
        """
        for text, delta, label, intent, padx in (
            ("▲ Seite", -1, "Vorherige Seite", UiIntent.DETAIL_NAVIGATE_UP, (0, 0)),
            ("Seite ▼", 1, "Nächste Seite", UiIntent.DETAIL_NAVIGATE_DOWN, (8, 0)),
        ):
            button = widgets.Button(parent, text=text, style="TButton", command=lambda d=delta: self._change_zuschnitt_page(d))
            button.pack(side=ui.LEFT, padx=padx)
            self._attach_hover_help(button, label=label, intent=intent)
        widgets.Label(parent, text="Abgabe", style="Muted.TLabel").pack(side=ui.LEFT, padx=(14, 4))
        self._abgabe_step_button(parent, "◄", -1, "Vorherige Abgabe, gleiche Seite", UiIntent.DETAIL_NAVIGATE_LEFT).pack(side=ui.LEFT, padx=(0, 4))
        student_dropdown = NavDropdown(parent, width=20, on_pick=lambda key: self._pick_after_saving(on_student_pick, key))
        student_dropdown.widget.pack(side=ui.LEFT)
        self._abgabe_step_button(parent, "►", 1, "Nächste Abgabe, gleiche Seite", UiIntent.DETAIL_NAVIGATE_RIGHT).pack(side=ui.LEFT, padx=(4, 0))
        widgets.Label(parent, text="Seite", style="Muted.TLabel").pack(side=ui.LEFT, padx=(10, 4))
        page_dropdown = NavDropdown(parent, width=9, on_pick=lambda key: self._pick_after_saving(on_page_pick, key))
        page_dropdown.widget.pack(side=ui.LEFT)
        return student_dropdown, page_dropdown

    def _abgabe_step_button(self, parent: widgets.Frame, text: str, delta: int, label: str, intent: str) -> widgets.Button:
        """A small ◄/► button beside an "Abgabe" dropdown: same move as ←/→.

        ``takefocus=False`` keeps the keyboard focus on the window, so ←/→ keep
        working after a click. The hover help shows the key bound to ``intent``.
        """
        button = widgets.Button(
            parent, text=text, width=3, style="TButton",
            command=lambda: self._change_zuschnitt_abgabe(delta), takefocus=False,
        )
        self._attach_hover_help(button, label=label, intent=intent)
        return button

    def _zuschnitt_step(self) -> str | None:
        """The shown Zuschnitt step: ``"reading"`` (Schritt 1), ``"extra"`` (Schritt 2) or ``None``."""
        if self._active_view != "reading":
            return None
        if self._detail_submode == "extra" and self._extra_mode_active:
            return "extra"
        if self._detail_submode == "reading" and self._reading_active:
            return "reading"
        return None

    def _change_zuschnitt_abgabe(self, delta: int, *, exact: bool = False) -> None:
        """←/→ and ◄/► (``exact=False``), Strg+←/→ (``exact=True``) in whichever step is shown; saves the selected region first."""
        step = self._zuschnitt_step()
        if step is None or not self._commit_reading_fields_if_possible():
            return
        if step == "extra":
            self._change_extra_student(delta, exact=exact)
        else:
            self._change_reading_student(delta, exact=exact)

    def _change_zuschnitt_page(self, delta: int) -> None:
        """↑/↓ and "▲ Seite"/"Seite ▼" in whichever step is shown; saves the selected region first."""
        step = self._zuschnitt_step()
        if step is None or not self._commit_reading_fields_if_possible():
            return
        if step == "extra":
            self._change_extra_page(delta)
        else:
            self._change_reading_page(delta)

    def _pick_after_saving(self, pick, key: Hashable) -> None:
        """A dropdown pick of either step: save the selected region, then go; a rejected input keeps page and dropdown."""
        if self._commit_reading_fields_if_possible():
            pick(key)
        elif self._extra_mode_active:
            self._sync_extra_nav_dropdowns()
        else:
            self._sync_reading_nav_dropdowns()

    def _report_no_other_abgabe(self, page: int, scope: str = "") -> None:
        """Strg+←/→ found nothing: say so in the status line, else the key would seem dead."""
        self._status_var.set(f"Keine andere Abgabe hat eine Seite {page}{scope}")

    # -- Schritt 1 ------------------------------------------------------------------

    def _reading_walk(self) -> list[tuple[int, int]]:
        """Schritt 1 in Schritt-2 form: ``[(student_index, page)]`` for every page of every PDF.

        Same shape as ``_extra_sequence``, so both steps change the Abgabe by the same
        rules (`cursor_for_student`, `cursor_for_student_step`). A person without any
        page keeps page 1, so nobody drops out of the walk.
        """
        return [(index, page) for index, student in enumerate(self._current_exam.students) for page in student.pages() or [1]]

    def _change_reading_student(self, delta: int, *, exact: bool = False) -> None:
        """Schritt 1: previous/next Abgabe, page kept as in Schritt 2 (`cursor_for_student_step`).

        With the Superseite on, all Abgaben lie on top of each other and the person
        list is locked: nothing changes, the status line says how to turn pages.
        """
        if not self._reading_active or not self._current_exam or not self._current_exam.students:
            return
        if bool(self._superpage_var.get()):
            self._status_var.set("Superseite: alle Abgaben übereinander – ↑/↓ wechseln die Seite")
            return
        walk = self._reading_walk()
        start = cursor_for_student(walk, self._reading_student_cursor, self._reading_page)
        cursor = cursor_for_student_step(walk, start, delta, exact=exact)
        if cursor is not None:
            self._reading_student_cursor, self._reading_page = walk[cursor]
            self._render_current_reading_page(turn_direction=-1 if delta < 0 else 1)
        elif exact:
            self._report_no_other_abgabe(self._reading_page)

    def _reading_page_choices(self) -> list[int]:
        """Selectable pages: every place with the Superseite on, else the current person's real pages."""
        student = self._get_reading_student()
        if bool(self._superpage_var.get()) or student is None:
            return list(range(1, self._max_available_page() + 1))
        return student.pages() or [1]

    def _sync_reading_nav_dropdowns(self) -> None:
        """Show the current person and page; the person list is locked while the Superseite is on."""
        exam = self._current_exam
        students = exam.students if exam is not None else []
        current = self._get_reading_student()
        self._reading_student_dropdown.set_items(
            [(student.student_id, self._name_with_sign(student)) for student in students],
            current.student_id if current is not None else None,
        )
        self._reading_student_dropdown.set_enabled(not bool(self._superpage_var.get()))
        new = new_places(exam, current) if current is not None and not self._shows_reading_superpage() else ()
        pages = [(page, with_sign(f"Seite {page}", page in new)) for page in self._reading_page_choices()] if students else []
        self._reading_page_dropdown.set_items(pages, self._reading_page)

    def _name_with_sign(self, student: StudentExam) -> str:
        """Entry of a person: with the dot while the person has pages from a Nachscan without a correction mark."""
        return with_sign(student.display_name, bool(new_places(self._current_exam, student)))

    def _on_reading_student_picked(self, student_id: Hashable) -> None:
        """Schritt-1 person pick: page kept like ←/→ (`cursor_for_student`); the list is locked in the Superseite."""
        if self._current_exam is not None and self._reading_active:
            for index, student in enumerate(self._current_exam.students):
                if student.student_id == student_id:
                    walk = self._reading_walk()
                    self._reading_student_cursor, self._reading_page = walk[cursor_for_student(walk, index, self._reading_page)]
                    self._render_current_reading_page()
                    break

    def _on_reading_page_picked(self, page: Hashable) -> None:
        """Schritt-1 page pick (1-based page number)."""
        self._change_reading_page(int(page) - self._reading_page)

    # -- Schritt 2 ------------------------------------------------------------------

    def _sync_extra_nav_dropdowns(self) -> None:
        """Show the current Schritt-2 person and page; entries come from the walk only."""
        exam = self._current_exam
        sequence = self._extra_sequence if exam is not None else []
        if not sequence:
            self._extra_student_dropdown.set_items([], None)
            self._extra_page_dropdown.set_items([], None)
            return
        self._extra_cursor = max(0, min(self._extra_cursor, len(sequence) - 1))
        student_index, page = sequence[self._extra_cursor]
        student_items = []
        for index in dict.fromkeys(item[0] for item in sequence):
            student = exam.students[index]
            student_items.append((student.student_id, self._name_with_sign(student)))
        current_id = exam.students[student_index].student_id
        self._extra_student_dropdown.set_items(student_items, current_id)
        new = new_places(exam, exam.students[student_index])
        page_items = [((current_id, p), with_sign(f"Seite {p}", p in new)) for s, p in sequence if s == student_index]
        self._extra_page_dropdown.set_items(page_items, (current_id, page))

    def _go_to_extra_cursor(self, cursor: int) -> None:
        """Show walk entry ``cursor`` (no-op if it is the current one)."""
        if not self._extra_mode_active or not self._extra_sequence or cursor == self._extra_cursor:
            return
        self._extra_cursor = cursor
        self._show_current_extra_page()

    def _change_extra_student(self, delta: int, *, exact: bool = False) -> None:
        """←/→, the ◄/► buttons (``exact=False``) and Strg+←/→ (``exact=True``): previous/next Abgabe.

        Keeps the page as far as possible (`cursor_for_student_step`). When Strg finds
        no other Abgabe with this page, the status line says so - otherwise the key
        would seem to do nothing.
        """
        if not self._extra_mode_active or not self._extra_sequence:
            return
        cursor = cursor_for_student_step(self._extra_sequence, self._extra_cursor, delta, exact=exact)
        if cursor is not None:
            self._go_to_extra_cursor(cursor)
        elif exact:
            _student_index, page = self._extra_sequence[self._extra_cursor]
            scope = "" if self._extra_all_pages_var.get() else " ohne Superseiten-Bereich"
            self._status_var.set(f"Keine andere Abgabe hat eine Seite {page}{scope}")

    def _on_extra_student_picked(self, student_id: Hashable) -> None:
        """Schritt-2 person pick: same page as now if the person has it, else like ←/→ (`cursor_for_student`)."""
        if self._current_exam is not None and self._extra_sequence:
            _current, page = self._extra_sequence[self._extra_cursor]
            for index, student in enumerate(self._current_exam.students):
                if student.student_id == student_id:
                    cursor = cursor_for_student(self._extra_sequence, index, page)
                    if cursor is not None:
                        self._go_to_extra_cursor(cursor)
                    break

    def _on_extra_page_picked(self, key: Hashable) -> None:
        """Schritt-2 page pick, key ``(student_id, page)``."""
        student_id, page = key
        if self._current_exam is not None:
            for cursor, (index, entry_page) in enumerate(self._extra_sequence):
                if entry_page == page and self._current_exam.students[index].student_id == student_id:
                    self._go_to_extra_cursor(cursor)
                    break
