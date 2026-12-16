"""Korrektur: Abhakeliste (Blattwerk addon) - scoring mode switch, ticking expectations, digit keys.

Mode per exam (`ExamProject.scoring_mode`). While the Abhakeliste scores the
current task (`_checklist_active`: mode on, the code is in the catalog and
`checklist_problem` has no objection), the points field is read-only and
shows the stored result, every numbered expectation of the horizon is a
bw-gui `Checkbox` (a tick on the content that saves at once - bw-gui toggle
contract R8; the mode "Abhakeliste" itself is a `Switch`), and the digit keys 1-9 and 0 (= 10) toggle those numbers
instead of typing points. GRENZE: numbers above 10 only by click.

**Bei allen Abgaben** (bw-gui R9): Ctrl+click on a box or Ctrl+1-9 apply one
expectation to every person of the correction who is not finished
(`_on_expectation_ticked_all`), like "Alle fertig": nobody has the tick -> all
get it, somebody has it -> all lose it; points typed by hand are skipped. The
result is named in the status line only (one undo step). A box shows the
Supercheck while the current person and every changeable person have the tick;
the boxes of a finished person are disabled (`_sync_expectation_boxes`, called
from the one lock place `_refresh_correction_completion_controls`).
GRENZE: Ctrl+0 stays "Zoom zurücksetzen" - expectation 10 for everybody only by
Ctrl+click.

**Abzug je Fehler** (`is_counted`: every deduction except the Lernhilfe) is a
bw-gui `CountBox`: click or digit +1 up to `max_count`, then 0; Shift+click -1
(`_on_expectation_counted`, one undo step each). User decisions: no group
action (Ctrl+click and Ctrl+digit count like a plain click/digit), no key for
-1 (Shift+digit depends on the keyboard layout).
"""

from __future__ import annotations

from typing import Callable

from app.adapters.gui.ui_intent_controller_checklist import BulkTickResult
from app.core.domain.blattwerk_catalog import CatalogTask
from app.core.domain.expectation_scoring import checklist_problem
from app.core.domain.models import SCORING_CHECKLIST, SCORING_POINTS, ExamProject

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.contracts.events import EventResult

POINTS_KEYS_HINT = "Tasten 1–9, 0: Punkte eintippen."
CHECKLIST_KEYS_HINT = (
    "Tasten 1–9, 0 (= 10): Erwartung abhaken – die Punkte ergeben sich daraus. "
    "Strg+Klick, Strg+1–9: bei allen nicht fertigen Abgaben. "
    "Abzüge je Fehler zählen mit jedem Druck weiter, Shift+Klick zählt zurück."
)
FINISHED_LOCK_HINT = "Fertig korrigiert – Häkchen sind gesperrt (Leertaste hebt das auf)."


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

    def _current_ticks(self, task: CatalogTask) -> list[int]:
        """Stored expectation indices of the current person for ``task``; a counted deduction repeats per mistake."""
        student = self._current_correction_student()
        if student is None or self._current_exam is None:
            return []
        return list(self._current_exam.expectation_ticks.get(student.student_id, {}).get(task.code, []))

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
        """A tick (click or digit key): save ticks + recomputed points as one undo step (`_save_own_checklist`)."""
        self._save_own_checklist(
            lambda exam, student_id, code: self._controller.toggle_expectation_immediate(
                exam=exam, student_id=student_id, task_code=code, index=index
            )
        )

    def _on_expectation_counted(self, index: int, requested: int) -> None:
        """A counted deduction (click, Shift+click, digit): store how often it applies, one undo step (`_save_own_checklist`)."""
        self._save_own_checklist(
            lambda exam, student_id, code: self._controller.set_expectation_count_immediate(
                exam=exam, student_id=student_id, task_code=code, index=index, count=requested
            )
        )

    def _save_own_checklist(self, save: Callable[[ExamProject, str, str], ExamProject | None]) -> None:
        """Run one change of the current person's Abhakeliste inside a box callback, then show the new points.

        The one path of tick and count: a finished person ("Fertig korrigiert")
        is locked; ``save(exam, student_id, code)`` is the controller call (it
        saves ticks + recomputed points as one undo step and returns the
        reloaded exam or ``None``). Raising `ChecklistRejected` makes the box
        roll back. The horizon is not redrawn here (this runs inside the
        clicked box's callback); only the points field and the completion
        controls follow.
        """
        if self._is_current_person_area_finished():  # the boxes are disabled then; kept as a guard
            self._status_var.set(FINISHED_LOCK_HINT)
            raise ChecklistRejected("finished")
        student = self._current_correction_student()
        code, _max = self._selected_correction_task()
        if self._controller is None or self._current_exam is None or student is None or code is None:
            raise ChecklistRejected("no context")
        updated = save(self._current_exam, student.student_id, code)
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
        """Digit key in the Abhakeliste: expectation 1-9, ``0`` = 10 - toggles a tick, counts a deduction +1 (same path as a click)."""
        number = 10 if digit == "0" else int(digit)
        item = self._expectation_boxes.get(number)
        if item is None:
            self._status_var.set(f"Keine Erwartung {number} bei dieser Aufgabe.")
        elif item.box.instate(["disabled"]):
            self._status_var.set(FINISHED_LOCK_HINT)
        else:
            item.box.invoke()
        return EventResult.HANDLED

    def _on_checklist_ctrl_digit(self, digit: str):
        """Ctrl+1-9 in the Abhakeliste: expectation ``digit`` for every changeable person (same path as Ctrl+click).

        Behaves like Ctrl+click on the box: a disabled box (current person
        finished) does nothing, here with the lock hint in the status line;
        a counted deduction has no group action and counts +1 like a click.
        """
        item = self._expectation_boxes.get(int(digit))
        if item is None:
            self._status_var.set(f"Keine Erwartung {digit} bei dieser Aufgabe.")
        elif item.box.instate(["disabled"]):
            self._status_var.set(FINISHED_LOCK_HINT)
        elif item.counted:
            item.box.invoke()
        else:
            self._on_expectation_ticked_all(int(digit))
        return EventResult.HANDLED

    def _on_expectation_ticked_all(self, number: int) -> None:
        """Ctrl+click / Ctrl+digit: expectation ``number`` for every person who is not finished; one undo step.

        Direction like "Alle fertig" (user decision): if none of the changeable
        people has the tick, all get it; as soon as one has it, all lose it.
        Which way it went is said by the status line only (Ctrl+Z undoes it).
        Runs inside the clicked box's callback, so the horizon is not redrawn;
        `_refresh_correction_completion_controls` re-syncs every box instead.
        """
        item = self._expectation_boxes.get(number)
        task = self._current_catalog_task()
        if item is None or task is None or self._controller is None or self._current_exam is None:
            return
        changeable = self._correction_changeable_student_ids()
        finished = len(self._correction_region_student_ids()) - len(changeable)
        if not changeable:
            self._status_var.set("Alle Abgaben sind fertig korrigiert – Häkchen sind gesperrt.")
            return
        ticks = self._current_exam.expectation_ticks
        requested = not any(item.index in ticks.get(student_id, {}).get(task.code, []) for student_id in changeable)
        updated, result = self._controller.set_expectation_for_persons_immediate(
            exam=self._current_exam, student_ids=changeable, task_code=task.code, index=item.index, ticked=requested
        )
        if updated is None:
            self._sync_expectation_boxes()
            return
        self._current_exam = updated
        self._show_saved_points()
        self._refresh_correction_completion_controls()
        self._status_var.set(bulk_tick_status(number, requested, result, finished))

    def _sync_expectation_boxes(self) -> None:
        """Value, lock and Supercheck of every embedded box from the stored ticks (bw-gui R7/R9: derived, never kept).

        * value = the current person's tick, or for a counted deduction how
          often it is stored (also after a group action or Strg+Z);
        * disabled while the current person is "Fertig korrigiert";
        * Supercheck (ticks only) = the current person has the tick and so has
          every person who may still change (`_correction_changeable_student_ids`).
        Called from `_refresh_correction_completion_controls` (the one lock
        place) and after the horizon is drawn.
        """
        student = self._current_correction_student()
        task = self._current_catalog_task()
        if not self._expectation_boxes or student is None or task is None or self._current_exam is None:
            return
        ticks = self._current_exam.expectation_ticks
        own_ticks = ticks.get(student.student_id, {}).get(task.code, [])
        locked = self._is_current_person_area_finished()
        changeable = self._correction_changeable_student_ids()
        for item in self._expectation_boxes.values():
            item.box.state(["disabled" if locked else "!disabled"])
            if item.counted:
                item.variable.set(own_ticks.count(item.index))
                continue
            own = item.index in own_ticks
            everyone = bool(changeable) and all(item.index in ticks.get(other, {}).get(task.code, []) for other in changeable)
            item.variable.set(own)
            item.box.set_all_selected(own and everyone)


def bulk_tick_status(number: int, ticked: bool, result: BulkTickResult, finished: int) -> str:
    """Status line after a group action: what happened and who was left out ("1 Abgabe", "3 Abgaben")."""

    def abgaben(count: int) -> str:
        return f"{count} Abgabe" if count == 1 else f"{count} Abgaben"

    text = f"Erwartung {number} bei {abgaben(result.changed)} {'abgehakt' if ticked else 'entfernt'}"
    skipped = []
    if result.skipped_hand_points:
        skipped.append(f"{abgaben(result.skipped_hand_points)} mit Handpunkten übersprungen")
    if finished:
        skipped.append(f"{abgaben(finished)} fertig korrigiert, unverändert")
    return text + (" – " + ", ".join(skipped) if skipped else "") + "."
