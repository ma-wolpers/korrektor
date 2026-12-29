"""Enter in the correction: save the points, mark the person as finished and show the next one.

Without it every person needs three keys (points, "Fertig", next). Points and "Fertig" are one
undo step (`save_score_immediate(finish=True)`). Enter goes to the next person who has the task and
is not finished yet, so the round ends by itself. The switch "Enter = weiter" turns it off; Enter in
the points field then only saves, as Escape always does.
"""

from __future__ import annotations

from korrektor.adapters.gui.local_keys import ENTER
from korrektor.adapters.gui.ui_intents import UiIntent

from bw_gui.contracts.events import EventResult
from bw_gui.runtime import ui, widgets
from bw_gui.widgets import FlowFrame, Switch

_KEEPS_ENTER = (widgets.Button, widgets.Radiobutton, widgets.Combobox, ui.Button, ui.Radiobutton)
"""Controls that may use Enter themselves while they have the focus."""


class MainWindowCorrectionGoOnMixin:
    """What Enter does in Schritt 1, and its switch."""

    def _add_go_on_switch(self, row: FlowFrame) -> None:
        """The switch "Enter = weiter" beside "Fertig" (a way the program works: bw-gui toggle contract R8)."""
        self._enter_goes_on_var = ui.BooleanVar(value=self.deps.runtime_settings.correction_enter_goes_on)
        self._enter_goes_on_switch = row.add(Switch(
            row, text="Enter = weiter", variable=self._enter_goes_on_var,
            on_change=lambda on: self._change_settings(correction_enter_goes_on=on),
        ))
        self._attach_hover_help(
            self._enter_goes_on_switch, shortcut=ENTER,
            label="Enter speichert die Punkte, markiert die Person als fertig und zeigt die nächste. Aus: Enter speichert nur",
        )

    def _enter_applies(self, event) -> bool:
        """``applies_when`` of Enter outside the points field: switched on, and no control that uses the key itself."""
        return self._enter_goes_on_var.get() and not isinstance(self._event_widget(event), _KEEPS_ENTER)

    def _on_enter_key(self, _event=None):
        """Enter outside of text fields (canvas, Abhakeliste)."""
        if not self._correction_keys_active():
            return None
        self._finish_and_go_on()
        return EventResult.HANDLED

    def _on_correction_points_commit(self, _event: object) -> EventResult:
        """Enter in the points field. Used up here, or `_on_enter_key` would go on once more from the next person."""
        if self._enter_goes_on_var.get():
            self._finish_and_go_on()
        else:
            self._leave_points_field()
        return EventResult.HANDLED

    def _finish_and_go_on(self) -> None:
        """Save, finish and go on; without points or after a rejected input everything stays, with a word why."""
        if not self._is_current_person_area_finished() and not self._finish_current_person():
            return
        code, _max_points = self._selected_correction_task()
        if not self._correction_changeable_student_ids():
            self._status_var.set(f"Aufgabe {code} ist bei allen fertig. ↓ zeigt die nächste Aufgabe.")
            return
        absent = self._correction_skipped_students()
        students = [self._current_exam.students[index] for index in self._correction_student_indices]
        finished = [student for student in students if self._is_person_area_finished(student.student_id)]
        cursor, passed = self._next_correction_cursor(1, [*absent, *finished])
        self._go_to_correction_cursor(cursor)
        without_task = [student for student in passed if student in absent]
        if without_task:
            self._status_var.set(f"Übersprungen: {self._skipped_names(without_task)}")

    def _finish_current_person(self) -> bool:
        """Mark the shown person as finished, with what stands in the points field or with the ticks of the Abhakeliste."""
        if self._checklist_active():
            if self._all_tasks_scored_for_current_area():
                self._on_correction_finished_toggled(True)
        elif not self._save_current_correction_score(finish=True):
            return False  # the message has said why
        if self._is_current_person_area_finished():
            return True
        what = "abhaken" if self._checklist_active() else "Punkte eintragen"
        self._status_var.set(f"Noch nicht bewertet: erst {what}, dann Enter.")
        return False
