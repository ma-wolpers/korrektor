from __future__ import annotations

from korrektor.adapters.gui.local_keys import ENTER, ESCAPE, bind_widget_keys
from korrektor.adapters.gui.main_window_correction_panel import MODULE_GRADE
from korrektor.adapters.gui.task_note_editor import TaskNoteEditor
from korrektor.core.domain.grading_catalog import parse_points_text, points_text
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.task_notes import TaskNote, names_for_class

from bw_gui.contracts.events import EventResult
from bw_gui.runtime import on_focus_change, ui, widgets


def typed_points(stored: str) -> str:
    """A stored points value as one types it ("2.00" -> "2", "1.50" -> "1,5"); a text that is no number stays as it is."""
    try:
        points = parse_points_text(stored)
    except ValueError:
        return stored
    return "" if points is None else points_text(points)


class MainWindowCorrectionFormMixin:
    def _build_correction_view_form_points(self) -> None:
        """Module "Bewerten": points with their maximum, the expectation horizon, the note on the task (the Fertig row stands above it)."""
        correction_form = widgets.Frame(self._correction_module(MODULE_GRADE), style="Surface.TFrame")
        correction_form.pack(fill=ui.X)
        correction_form.columnconfigure(1, weight=1)
        correction_form.columnconfigure(2, weight=0)

        widgets.Label(correction_form, text="Erreichte Punkte", style="Muted.TLabel").grid(
            row=0,
            column=0,
            sticky=ui.W,
            padx=(0, 6),
            pady=4,
        )
        points_row = widgets.Frame(correction_form, style="Surface.TFrame")
        points_row.grid(row=0, column=1, columnspan=2, sticky=ui.W, pady=4)
        self._correction_points_var = ui.StringVar(value="")
        self._correction_points_entry = widgets.Entry(points_row, textvariable=self._correction_points_var, width=8)
        self._correction_points_entry.pack(side=ui.LEFT)
        # "von 4 P (Bonus)" right of the field (it was "Max: 4" in the header row).
        self._correction_max_points_var = ui.StringVar(value="")
        widgets.Label(points_row, textvariable=self._correction_max_points_var, style="Muted.TLabel").pack(side=ui.LEFT, padx=(6, 0))
        on_focus_change(self._correction_points_entry, on_lost=self._on_correction_points_focus_out)
        bind_widget_keys(
            self._correction_points_entry,
            ((ENTER, "correction.points.commit", self._on_correction_points_commit),
             (ESCAPE, "correction.points.escape", self._on_correction_points_escape),
             *self._points_entry_hotkey_rows()),
        )

        self._build_correction_expectations(correction_form)  # row 1: directly below the points field

        self._correction_note = TaskNoteEditor(
            correction_form, store=self._store_task_note, leave=lambda: self.root.focus_set(), hover_help=self._attach_hover_help,
            style="Surface.TFrame",
        )
        self._correction_note.frame.grid(row=3, column=0, columnspan=3, sticky=ui.EW, pady=(10, 0))  # row 2: "Fertig"

        self._correction_form_frame = correction_form

    def _show_saved_points(self) -> None:
        """Show the stored points of the current person and task in the points field (empty = unscored).

        The one place that fills the field from the score CSV: on every switch of
        person or task, after Strg+Z/Strg+Y and after every tick of the
        Abhakeliste. The CSV keeps two decimals ("2.00"); the field shows the
        points as one types them (`points_text`: "2", "1,5").
        """
        student = self._current_correction_student()
        code, _max = self._selected_correction_task()
        if self._controller is None or self._current_exam is None or student is None or code is None:
            return
        saved = self._controller.load_saved_points(exam=self._current_exam, student_id=student.student_id, task_code=code)
        self._correction_points_var.set(typed_points(saved or ""))

    def _save_current_correction_score(self, *, finish: bool = False) -> bool:
        """Save the points field for the current person and task (Schritt 1 only; Schritt 2 has no points field).

        Called on Enter/Escape, on focus loss and before every switch of
        person, task or step. ``finish``: points also make the person finished, in the same undo step. Not re-entrant (`CommitGuard`): a rejected value
        shows its message once, although the dialog's focus change fires the
        field's <FocusOut>.

        Returns:
            ``False`` only if the value was rejected (message shown), ``True``
            if saved or there was nothing to save (`CommitGuard` contract).
        """
        return self._correction_score_guard.run(lambda: self._save_current_correction_score_once(finish))

    def _save_current_correction_score_once(self, finish: bool) -> bool:
        """One attempt of `_save_current_correction_score` (same return contract, see there)."""
        if not self._correction_mode_active or self._controller is None or self._current_exam is None:
            return True
        if self._correction_in_results_step():
            return True
        if self._is_current_person_area_finished():
            return True
        if self._checklist_active():
            return True  # the Abhakeliste writes the points itself; the read-only field is no source
        student = self._current_correction_student()
        if student is None:
            return True
        task_code, max_points = self._selected_correction_task()
        if task_code is None:
            return True
        saved = self._controller.save_score_immediate(
            exam=self._current_exam,
            student_id=student.student_id,
            task_code=task_code,
            points_text=self._correction_points_var.get(),
            max_points_text=f"{max_points:g}",
            finish=finish,
        )
        if finish:
            self._apply_detail_labels(self._current_exam)
        self._refresh_correction_completion_controls()
        return saved

    def _show_task_note(self) -> None:
        """Show the note on the current task."""
        code, _max_points = self._selected_correction_task()
        notes = self._current_exam.task_notes if self._current_exam is not None else {}
        self._correction_note.show(code, notes.get(code or "", TaskNote()))

    def _store_task_note(self, code: str, note: TaskNote) -> bool:
        """Store the note on a task, for the field here and the one in the evaluation; ``False`` if that failed.

        A name in a text for the class is stored too, but said once: everybody reads the same text.
        """
        if self._controller is None or self._current_exam is None:
            return True
        persons = [student.display_name for student in self._current_exam.students]
        known = names_for_class(self._current_exam.task_notes.get(code, TaskNote()), persons)
        updated = self._controller.set_task_note_immediate(exam=self._current_exam, task_code=code, note=note)
        if updated is None:
            return False
        self._current_exam = updated
        if names := [name for name in names_for_class(note, persons) if name not in known]:
            messagebox.showwarning(
                "Name im Text für die Klasse",
                f"Der Text zu Aufgabe {code} enthält: {', '.join(names)}.\n\nAuf der Feedbackseite lesen alle denselben Text.",
            )
        return True

    def _on_correction_points_focus_out(self, _event: object) -> None:
        """Save the points field when it loses focus."""
        self._save_current_correction_score()

    def _on_correction_points_escape(self, _event: object) -> EventResult:
        """Escape in the points field: save and leave it. The key is used up, or it would leave the correction as well."""
        self._leave_points_field()
        return EventResult.HANDLED

    def _leave_points_field(self) -> None:
        """Save, leave the field unless the value was rejected.

        After a rejection the focus stays for correcting the value; leaving
        would fire <FocusOut> and repeat the message (see `CommitGuard`).
        """
        if self._save_current_correction_score():
            self.root.focus_set()
