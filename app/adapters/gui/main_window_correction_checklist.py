"""Korrektur: Abhakeliste (Blattwerk addon) - scoring mode switch, ticking expectations, digit keys.

Mode per exam (`ExamProject.scoring_mode`). While the Abhakeliste scores the
current task (`_checklist_active`: mode on, the code is in the catalog and
`checklist_problem` has no objection), the points field is read-only and
shows the stored result, every numbered expectation of the horizon is a
bw-gui `Checkbox` (a tick on the content that saves at once - bw-gui toggle
contract R8; the mode "Abhakeliste" itself is a `Switch`), and the digit keys 1-9 and 0 (= 10) toggle those numbers
instead of typing points. GRENZE: numbers above 10 only by click.
GRENZE: a deduction is one tick, i.e. subtracted once; several mistakes of
the same kind are entered by hand in the points field (which drops the
ticks, user decision). Otherwise everything stays as without the addon.
"""

from __future__ import annotations

from app.core.domain.blattwerk_catalog import CatalogTask
from app.core.domain.expectation_scoring import checklist_problem
from app.core.domain.models import SCORING_CHECKLIST, SCORING_POINTS

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.contracts.events import EventResult

POINTS_KEYS_HINT = "Tasten 1–9, 0: Punkte eintippen."
CHECKLIST_KEYS_HINT = "Tasten 1–9, 0 (= 10): Erwartung abhaken – die Punkte ergeben sich daraus."


class ChecklistRejected(Exception):
    """Raised from a toggle callback so bw-gui rolls the mode switch or the tick back (the change was not saved)."""


class MainWindowCorrectionChecklistMixin:
    """Behaviour of the Abhakeliste; the horizon view (`MainWindowCorrectionExpectationsMixin`) draws the boxes."""

    def _checklist_problem_for_current_task(self) -> str | None:
        """Why the Abhakeliste cannot score the current task (``None`` = it can, or there is no catalog task)."""
        task = self._current_catalog_task()
        code, max_points = self._selected_correction_task()
        if task is None or code is None:
            return None
        return checklist_problem(task, max_points)

    def _checklist_active(self) -> bool:
        """True while the Abhakeliste scores the current task (mode on, catalog task, contract check passed)."""
        exam = self._current_exam
        if exam is None or exam.scoring_mode != SCORING_CHECKLIST or self._current_catalog_task() is None:
            return False
        return self._checklist_problem_for_current_task() is None

    def _current_ticks(self, task: CatalogTask) -> set[int]:
        """Ticked expectation indices of the current person for ``task``."""
        student = self._current_correction_student()
        if student is None or self._current_exam is None:
            return set()
        return set(self._current_exam.expectation_ticks.get(student.student_id, {}).get(task.code, []))

    def _checklist_hint(self) -> str:
        """Hint line below the horizon title: the digit keys of the mode, or why the Abhakeliste is off here."""
        exam = self._current_exam
        if exam is None or exam.scoring_mode != SCORING_CHECKLIST:
            return POINTS_KEYS_HINT
        problem = self._checklist_problem_for_current_task()
        if problem is not None:
            return f"Abhakeliste hier nicht möglich: {problem} {POINTS_KEYS_HINT}"
        return CHECKLIST_KEYS_HINT

    def _on_scoring_mode_switched(self, requested: bool) -> None:
        """Switch "Abhakeliste": save the open fields, store the mode (one undo step), redraw form and horizon.

        Points and comment are committed first (`_commit_points_if_possible`),
        because the redraw reloads both from storage. The mode switch itself
        lives in the horizon's title row and is not rebuilt by the redraw.
        """
        if self._controller is None or self._current_exam is None:
            raise ChecklistRejected("no exam")
        if not self._commit_points_if_possible():
            raise ChecklistRejected("input rejected")
        updated = self._controller.set_scoring_mode_immediate(
            exam=self._current_exam, mode=SCORING_CHECKLIST if requested else SCORING_POINTS
        )
        if updated is None:
            raise ChecklistRejected("not saved")
        self._current_exam = updated
        self._refresh_correction_task_meta(load_saved_points=True)

    def _on_expectation_ticked(self, index: int, requested: bool) -> None:
        """A tick (click or digit key): save ticks + recomputed points as one undo step, show the new points.

        The horizon is not redrawn here (this runs inside the clicked
        box's callback); only the points field and the completion
        controls follow. A finished person ("Fertig korrigiert") is locked.
        """
        if self._is_current_person_area_finished():
            self._status_var.set("Fertig korrigiert – Häkchen sind gesperrt (Leertaste hebt das auf).")
            raise ChecklistRejected("finished")
        student = self._current_correction_student()
        code, _max = self._selected_correction_task()
        if self._controller is None or self._current_exam is None or student is None or code is None:
            raise ChecklistRejected("no context")
        updated = self._controller.toggle_expectation_immediate(
            exam=self._current_exam, student_id=student.student_id, task_code=code, index=index
        )
        if updated is None:
            raise ChecklistRejected("not saved")
        self._current_exam = updated
        self._show_saved_points()
        self._refresh_correction_completion_controls()

    def _show_saved_points(self) -> None:
        """Show the stored points of the current person and task in the (read-only) points field.

        While the Abhakeliste scores a task the field is only a display of the
        score CSV; called after every tick and on every horizon refresh
        (task/person switch, Strg+Z/Strg+Y), so it never shows a stale value.
        """
        student = self._current_correction_student()
        code, _max = self._selected_correction_task()
        if self._controller is None or self._current_exam is None or student is None or code is None:
            return
        saved = self._controller.load_saved_points(exam=self._current_exam, student_id=student.student_id, task_code=code)
        self._correction_points_var.set(saved or "")

    def _on_checklist_digit(self, digit: str):
        """Digit key in the Abhakeliste: toggle expectation 1-9, ``0`` = 10 (the same path as a click)."""
        number = 10 if digit == "0" else int(digit)
        box = self._expectation_boxes.get(number)
        if box is None:
            self._status_var.set(f"Keine Erwartung {number} bei dieser Aufgabe.")
            return EventResult.HANDLED
        if str(box.cget("state")) != "disabled":
            box.invoke()
        return EventResult.HANDLED
