"""Korrektur: show what came with a Nachscan and is still to be corrected.

Schritt 1 (tasks): the label "● neu" beside the heading of every Bereich that is new
for the shown person and task, a note in the selection "Abgabe" and, in
"Aufgabe", for how many persons the task is new. It ends per person and task, as soon
as the task is evaluated (`page_origin.new_task_regions`). Schritt 2 (whole
pages) follows the rule of Zuschnitt and Scan-Werkstatt (`page_origin.new_places`).

An exam without a Nachscan looks as it always did, and no score file is read for it.
"""

from __future__ import annotations

from collections.abc import Mapping

from korrektor.adapters.gui.page_origin_label import ORIGIN_TAG, draw_origin_label
from korrektor.adapters.gui.page_origin_texts import NEW_SIGN
from korrektor.core.domain.models import StudentExam
from korrektor.core.domain.page_origin import new_places, new_task_regions


class MainWindowCorrectionOriginMixin:
    """Labels on the correction canvas and signs in its selections."""

    _correction_new_regions: dict[tuple[str, str], frozenset[str]] = {}
    """What is new now, as the selections show it (`new_task_regions`)."""
    _correction_heading_ends: dict[str, tuple[float, float]] = {}
    """Canvas point behind the heading of every shown Bereich, per ``region_id``; filled while rendering."""

    def _read_new_regions(self, scores: Mapping[str, Mapping[str, float]] | None = None) -> bool:
        """Find out anew what is new; ``True`` if that changed. ``scores``: the score file, if the caller has just read it."""
        exam, new = self._current_exam, {}
        if exam is not None and self._controller is not None and any(student.added_pages for student in exam.students):
            new = new_task_regions(exam, self._controller.load_scores_for_exam(exam=exam) if scores is None else scores)
        changed = new != self._correction_new_regions
        self._correction_new_regions = new
        return changed

    def _show_correction_origin(self, scores: Mapping[str, Mapping[str, float]] | None = None) -> None:
        """Draw the labels of the shown person anew, and bring the selections up to date if something is no longer new.

        Every way to evaluate a task ends in `_render_correction_annotations` (marks) or
        `_refresh_correction_completion_controls` (points, ticks, "Fertig"); both call this, undo included.
        """
        changed = self._read_new_regions(scores)
        canvas, student = self._correction_canvas, self._current_correction_student()
        canvas.delete(ORIGIN_TAG)
        if student is not None and self._correction_in_results_step():
            new = new_places(self._current_exam, student)
            if new and self._correction_segments and not self._results_superpage_var.get():
                draw_origin_label(canvas, 6, 6, new=self._results_page in new)
        elif student is not None:
            for region_id in self._correction_new_regions.get((student.student_id, self._correction_task_code), ()):
                if region_id in self._correction_heading_ends:
                    draw_origin_label(canvas, *self._correction_heading_ends[region_id], new=True)
        if changed:
            self._refresh_correction_nav_dropdowns()

    def _is_new_in_correction(self, student: StudentExam) -> bool:
        """Whether the selection "Abgabe" marks ``student``: something new for the current task, in Schritt 2 on any page."""
        if self._correction_in_results_step():
            return bool(new_places(self._current_exam, student))
        return (student.student_id, self._correction_task_code) in self._correction_new_regions

    def _new_count_text(self, code: str) -> str:
        """Ending of a task in the selection "Aufgabe": " · ● 3" while it is new for three persons, else empty."""
        count = sum(new_code == code for _student, new_code in self._correction_new_regions)
        return f" · {NEW_SIGN} {count}" if count else ""
