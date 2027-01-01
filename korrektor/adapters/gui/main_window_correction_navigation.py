"""Correction view navigation: current task and person, their dropdowns and the arrow-key moves.

The current task is ``self._correction_task_code`` (a task code, ``None`` before the
correction starts) and the current person is ``self._correction_cursor`` (position in
``self._correction_student_indices``). Both dropdowns only *show* this state
(``NavDropdown``); every move - dropdown pick, ↑/↓, Strg+↑/↓, ←/→, ◄/► beside the person dropdown -
runs through ``_go_to_correction_task`` or ``_go_to_correction_cursor``, which save the
points and note of the *current* task/person first and only then switch.

Persons without the current task (`_correction_skipped_students`: page missing in the
scan) are passed over by ←/→ and by a task change; the person dropdown still offers
them, in case points come from the paper.
"""

from __future__ import annotations

from collections.abc import Hashable

from korrektor.adapters.gui.evaluation_format import task_label
from korrektor.adapters.gui.nav_dropdown import NavDropdown
from korrektor.adapters.gui.page_origin_texts import NEW_TEXT
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.task_regions import absent_tasks, missing_task_pages
from korrektor.core.domain.task_spec import main_task_of

from bw_gui.runtime import ui, widgets


class MainWindowCorrectionNavigationMixin:
    """Task/person state of the correction view and every way to change it."""

    def _build_correction_nav_dropdowns(self, parent: widgets.Frame) -> None:
        """Add "Aufgabe" (Schritt 1) / "Seite" (Schritt 2) and "Abgabe" dropdowns to the header of the correction.

        Each label+dropdown pair sits in its own frame, so the step switch
        (`_show_correction_step`) swaps "Aufgabe" and "Seite" in place, before
        the "Abgabe" pair.

        Args:
            parent: Their place in the header.
        """
        self._correction_task_nav_frame = widgets.Frame(parent, style="Surface.TFrame")
        self._correction_task_nav_frame.pack(side=ui.LEFT)
        widgets.Label(self._correction_task_nav_frame, text="Aufgabe", style="Muted.TLabel").pack(side=ui.LEFT, padx=(0, 4))
        self._correction_task_dropdown = NavDropdown(self._correction_task_nav_frame, width=14, on_pick=self._on_correction_task_picked)
        self._correction_task_dropdown.widget.pack(side=ui.LEFT)
        self._results_page_nav_frame = widgets.Frame(parent, style="Surface.TFrame")
        widgets.Label(self._results_page_nav_frame, text="Seite", style="Muted.TLabel").pack(side=ui.LEFT, padx=(0, 4))
        self._results_page_dropdown = NavDropdown(self._results_page_nav_frame, width=22, on_pick=self._on_results_page_picked)
        self._results_page_dropdown.widget.pack(side=ui.LEFT)
        self._correction_student_nav_frame = widgets.Frame(parent, style="Surface.TFrame")
        self._correction_student_nav_frame.pack(side=ui.LEFT)
        widgets.Label(self._correction_student_nav_frame, text="Abgabe", style="Muted.TLabel").pack(side=ui.LEFT, padx=(14, 4))
        # ◄ dropdown ► (the arrows were "◄ Person"/"Person ►" below the right column).
        self._student_step_button("◄", -1, "Vorherige Person", UiIntent.DETAIL_NAVIGATE_LEFT).pack(side=ui.LEFT, padx=(0, 4))
        self._correction_student_dropdown = NavDropdown(self._correction_student_nav_frame, width=26, on_pick=self._on_correction_student_picked)
        self._correction_student_dropdown.widget.pack(side=ui.LEFT)
        self._student_step_button("►", 1, "Nächste Person", UiIntent.DETAIL_NAVIGATE_RIGHT).pack(side=ui.LEFT, padx=(4, 0))

    def _student_step_button(self, text: str, delta: int, label: str, intent: str) -> widgets.Button:
        """A small ◄/► button beside the person dropdown: same move as ←/→ (saves first, `_change_correction_student`)."""
        button = widgets.Button(
            self._correction_student_nav_frame, text=text, width=3, style="TButton",
            command=lambda: self._change_correction_student(delta), takefocus=False,
        )
        self._attach_hover_help(button, label=label, intent=intent)
        return button

    def _refresh_correction_nav_dropdowns(self) -> None:
        """Show the current task and person in the dropdowns (entries rebuilt only when changed).

        Called after every move and after an in-place reload, so a person renamed
        meanwhile shows the new name. Never triggers a pick.
        """
        self._read_new_regions()
        task_items = [
            (code, task_label(code, max_points, self._correction_task_is_bonus(code)) + self._new_count_text(code))
            for code, max_points in self._correction_task_items
        ]
        self._correction_task_dropdown.set_items(task_items, self._correction_task_code)
        student_items: list[tuple[Hashable, str]] = []
        if self._current_exam is not None:
            skipped = {student.student_id for student in self._correction_skipped_students()}
            for index in self._correction_student_indices:
                student = self._current_exam.students[index]
                notes = [f"{len(student_items) + 1}/{len(self._correction_student_indices)}"]
                if student.student_id in skipped:
                    notes.append(self._absence_text(student))
                if self._is_new_in_correction(student):
                    notes.append(NEW_TEXT)
                student_items.append((student.student_id, f"{student.display_name} ({', '.join(notes)})"))
        current = self._current_correction_student()
        self._correction_student_dropdown.set_items(student_items, current.student_id if current else None)
        self._results_page_dropdown.set_items(self._results_page_items(), self._results_page)

    def _current_correction_student(self) -> StudentExam | None:
        """The person currently shown in the correction view, or ``None``."""
        if not self._current_exam or not self._correction_student_indices:
            return None
        index = self._correction_student_indices[self._correction_cursor]
        return self._current_exam.students[index]

    def _selected_correction_task(self) -> tuple[str | None, float]:
        """``(code, max_points)`` of the current task, or ``(None, 0.0)``."""
        for code, max_points in self._correction_task_items:
            if code == self._correction_task_code:
                return code, max_points
        return None, 0.0

    def _correction_task_is_bonus(self, code: str | None) -> bool:
        """True if ``code`` is a bonus task of the current exam (shorthand ``2c:2?``)."""
        exam = self._current_exam
        return exam is not None and any(task.code == code and task.is_bonus for task in exam.tasks)

    def _correction_skipped_students(self) -> list[StudentExam]:
        """Persons who do not have the current task (`absent_tasks`), in order; nobody in Schritt 2 (whole pages).

        The scores are only read if somebody has no region for the task: points
        recorded anyway bring the person back into the round.
        """
        exam, code = self._current_exam, self._correction_task_code
        if exam is None or code is None or self._controller is None or self._correction_in_results_step():
            return []
        students = [exam.students[index] for index in self._correction_student_indices]
        without = [student for student in students if code in absent_tasks(exam, student, {})]
        if not without:
            return []
        scores = self._controller.load_scores_for_exam(exam=exam)
        return [student for student in without if code in absent_tasks(exam, student, scores.get(student.student_id, {}))]

    def _absence_text(self, student: StudentExam) -> str:
        """Why ``student`` does not have the current task: "Seite fehlt" or "kein Bereich"."""
        return "Seite fehlt" if missing_task_pages(self._current_exam, self._correction_task_code, student) else "kein Bereich"

    def _next_correction_cursor(self, delta: int, skipped: list[StudentExam]) -> tuple[int, list[StudentExam]]:
        """Cursor of the next person in direction ``delta`` who has the task, and who is passed over on the way.

        The cursor may lie outside the list (`_go_to_correction_cursor` wraps it).
        If nobody else has the task it is the current one after a full round.
        """
        skipped_ids = {student.student_id for student in skipped}
        cursor, passed = self._correction_cursor, []
        for _ in self._correction_student_indices:
            cursor += delta
            student = self._current_exam.students[self._correction_student_indices[cursor % len(self._correction_student_indices)]]
            if student.student_id not in skipped_ids:
                break
            passed.append(student)
        return cursor, passed

    def _start_task_with_present_person(self) -> None:
        """After the current task changed: move on if the shown person does not have it, and name everyone skipped.

        Only sets the cursor; the caller renders. Nothing is saved here, the
        entries of the previous task were saved before the code changed.
        """
        skipped = self._correction_skipped_students()
        if not skipped:
            return
        if self._current_correction_student() in skipped:
            cursor, _passed = self._next_correction_cursor(1, skipped)
            self._set_correction_cursor(cursor)
        self._status_var.set(f"Aufgabe {self._correction_task_code} wird übersprungen bei: {self._skipped_names(skipped)}")

    def _set_correction_cursor(self, cursor: int) -> None:
        """Make the person at ``cursor`` (wrapped) the current one; saves and renders nothing, that is up to the caller."""
        self._correction_cursor = cursor % len(self._correction_student_indices)
        self._student_cursor = self._correction_student_indices[self._correction_cursor]
        self._refresh_active_student_label()

    def _skipped_names(self, students: list[StudentExam]) -> str:
        """"Ben (Seite fehlt), Cleo (kein Bereich)" for the status line."""
        return ", ".join(f"{student.display_name} ({self._absence_text(student)})" for student in students)

    def _go_to_correction_task(self, code: str, *, cursor: int | None = None) -> None:
        """Switch to task ``code``: save the current task's entries, then show all regions of ``code``.

        A person without the new task is left for the next one who has it, unless ``cursor``
        says whom to show (the place of an undone step). A code that is not a task, or the
        current one, changes nothing.
        """
        if not self._correction_mode_active or code == self._correction_task_code:
            return
        if code not in [item[0] for item in self._correction_task_items]:
            return
        self._commit_points_if_possible()
        self._correction_task_code = code
        if cursor is None:
            self._start_task_with_present_person()
        else:
            self._set_correction_cursor(cursor)
        self._on_correction_task_switched()
        self._refresh_correction_nav_dropdowns()
        self._focus_first_input_field()

    def _correction_view_at_bottom(self) -> bool:
        """True if the preview shows its lower end - also when everything fits and nothing scrolls.

        Tk reports ``yview() == (0.0, 1.0)`` for content that fits, so one test covers
        both "scrolled to the very bottom" and "no scrolling at all".
        """
        return float(self._correction_canvas.yview()[1]) >= 1.0 - 1e-3

    def _go_to_correction_cursor(self, cursor: int) -> None:
        """Switch to the person at ``cursor`` (same task), cancelling any Supersymbol filter.

        The entries of the current person are saved before the cursor moves.
        Scrolling: the preview keeps its scroll position (Tk keeps the pixel origin,
        clamped to the new content) - unless it was at the bottom before the switch
        (incl. "everything visible"), then the new person's preview is scrolled to
        its bottom as well, so working through the last region of a task stays at
        the same place from person to person. Afterwards the PDF of the next
        person in the direction of the move is preloaded (S2b).
        """
        if not self._correction_mode_active or not self._correction_student_indices:
            return
        stick_to_bottom = self._correction_view_at_bottom()
        self._cancel_supersymbol_filter()
        self._commit_points_if_possible()
        direction = -1 if cursor < self._correction_cursor else 1  # before wrapping: -1 → back, n → forward
        self._set_correction_cursor(cursor)
        self._mark_selection.clear()
        self._refresh_correction_task_meta(load_saved_points=True)
        self._render_correction_preview()
        if stick_to_bottom:
            self._correction_canvas.yview_moveto(1.0)
        self._refresh_correction_completion_controls()
        self._refresh_correction_nav_dropdowns()
        self._focus_first_input_field()
        self._preload_neighbour_pdf(self._correction_student_indices, self._correction_cursor, direction)

    def _on_correction_task_picked(self, code: Hashable) -> None:
        """Task dropdown pick (user only)."""
        self._go_to_correction_task(str(code))

    def _on_correction_student_picked(self, student_id: Hashable) -> None:
        """Person dropdown pick (user only): move the cursor to that person."""
        if self._current_exam is None:
            return
        for cursor, index in enumerate(self._correction_student_indices):
            if self._current_exam.students[index].student_id == student_id:
                self._go_to_correction_cursor(cursor)
                return

    def _cycle_correction_task(self, delta: int) -> None:
        """↑/↓: previous/next (sub)task (4A -> 4B -> ... -> 5A), wrapping around."""
        if not self._correction_mode_active or not self._correction_task_items:
            return
        codes = [item[0] for item in self._correction_task_items]
        current = codes.index(self._correction_task_code) if self._correction_task_code in codes else 0
        self._go_to_correction_task(codes[(current + delta) % len(codes)])

    def _cycle_correction_main_task(self, delta: int) -> None:
        """Strg+↑/↓: first subtask of the next/previous main task (4B -> 5A; ↑ from 5B -> 4A), wrapping around."""
        if not self._correction_mode_active or not self._correction_task_items:
            return
        code, _max_points = self._selected_correction_task()
        codes = [item[0] for item in self._correction_task_items]
        mains = list(dict.fromkeys(main_task_of(item) for item in codes))
        current = mains.index(main_task_of(code)) if code is not None else 0
        target = mains[(current + delta) % len(mains)]
        self._go_to_correction_task(next(item for item in codes if main_task_of(item) == target))

    def _change_correction_student(self, delta: int) -> None:
        """←/→ and "◄ Person"/"Person ►": next/previous person who has the task, wrapping around; names who was skipped."""
        if not self._correction_mode_active or not self._correction_student_indices:
            return
        cursor, passed = self._next_correction_cursor(delta, self._correction_skipped_students())
        self._go_to_correction_cursor(cursor)
        if passed:
            self._status_var.set(f"Übersprungen: {self._skipped_names(passed)}")
