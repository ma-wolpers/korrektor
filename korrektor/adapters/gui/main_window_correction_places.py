"""Going to the place of an undone or redone step in the correction (Mixin).

Without it Strg+Z changes the page of somebody who is not on the screen, and the only trace is
a line of text. The controller calls `show_step_place` after the exam was reloaded - not before:
leaving a person saves the points field, and until the reload that field still holds the undone
value, so going there first would take the undo back.
"""

from __future__ import annotations

from korrektor.adapters.gui.canvas_zoom import center_canvas_on
from korrektor.adapters.gui.main_window_constants import CORRECTION_STEP_RESULTS, CORRECTION_STEP_TASKS
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.step_place import StepPlace


class MainWindowCorrectionPlacesMixin:
    """Shows where an undone step was made, with the moves the user has too."""

    def open_exam(self) -> ExamProject | None:
        """The exam that is open now, for the controller (names of persons in the texts of the history)."""
        return self._current_exam

    def show_step_place(self, place: StepPlace) -> None:
        """Make the change visible: right step, person, task or page, and scrolled to the mark.

        Moves only as far as necessary. If the person shown is among those the step
        touched, they stay; a task that shares the Bereich of the mark stays too. Outside
        the correction, or if another exam is open, nothing moves (the status line
        names the place).
        """
        exam = self._current_exam
        if exam is None or exam.exam_id != place.exam_id or self._active_view != "correction" or not self._correction_mode_active:
            return
        pages = place.result_pages
        self._switch_correction_step(CORRECTION_STEP_RESULTS if pages else CORRECTION_STEP_TASKS)
        cursor = self._correction_cursor_of(place)
        code = self._correction_task_code if pages else self._correction_task_of(place, exam)
        if code != self._correction_task_code:
            self._go_to_correction_task(code, cursor=cursor)
        elif cursor != self._correction_cursor:
            self._go_to_correction_cursor(cursor)
        if pages and self._results_page not in pages:
            self._go_to_results_page(pages[0])
        self._scroll_to_marks_of(place)

    def _correction_cursor_of(self, place: StepPlace) -> int:
        """Cursor of the person to show: the current one if the step touched them, else the first it touched."""
        students = self._current_exam.students
        touched = [
            cursor for cursor, index in enumerate(self._correction_student_indices) if students[index].student_id in place.student_ids
        ]
        return self._correction_cursor if not touched or self._correction_cursor in touched else touched[0]

    def _correction_task_of(self, place: StepPlace, exam: ExamProject) -> str | None:
        """Task to show: the current one if it shows the change, else the one it was made in, else one of the same Bereich."""
        visible = place.visible_under(exam)
        if not visible or self._correction_task_code in visible:
            return self._correction_task_code
        codes = [code for code, _max_points in self._correction_task_items if code in visible]
        return next((code for code in codes if code in place.task_codes), codes[0] if codes else self._correction_task_code)

    def _scroll_to_marks_of(self, place: StepPlace) -> None:
        """Bring the first mark of the shown person into view, or the spot where it was; no movement if it is visible."""
        student = self._current_correction_student()
        for known in place.marks:
            mark = self._annotation_by_id(known.annotation_id) or known
            segment = self._segment_for_annotation(mark)
            if student is None or mark.student_pdf != student.pdf_filename or segment is None:
                continue
            canvas = self._correction_canvas
            x, y = self._pdf_to_canvas_coords(mark.x, mark.y, segment)
            left, top = canvas.canvasx(0), canvas.canvasy(0)
            if not (left <= x <= left + canvas.winfo_width() and top <= y <= top + canvas.winfo_height()):
                _x0, _y0, width, height = map(float, str(canvas.cget("scrollregion")).split())
                center_canvas_on(canvas, x, y, (width, height))
            return
