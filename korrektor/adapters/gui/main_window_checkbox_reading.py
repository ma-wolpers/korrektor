"""Korrektur: "Kreuze lesen" - the crosses in Blattwerk's check boxes become points (Schulpilot Stufe 2.12).

Flow (one button in the correction's header, Schritt 1, only when the exam has check
boxes and the copy of its print, `_checkbox_source`):

1. Typed points are saved first (`_commit_points_if_possible`).
2. A `SlicedRun` reads every box of every person (`checkbox_detection.read_checkboxes`)
   on the page of their scan that holds that page of the print (`template_alignment.places_of`,
   the rule the regions use). The window stays usable; Esc stops it, nothing changes.
3. `plan_read_points` decides; differing stored points are asked about **once**
   (`hand_points_question`), Abbrechen writes nothing.
4. One undo step (`set_read_points_immediate`), "Fertig" never; then the status line
   and at most one message (`reading_message`).

Unclear codes ("zu prüfen") are kept for the open window (`_checkbox_unclear`, keyed by
exam): the line under the header names them while that person's task is shown and still
unscored. GRENZE(kreuze-pruefen): the hint is gone after a restart; the codes stay unscored,
so the round of the correction still reaches them. Leaving the correction stops a run.
"""

from __future__ import annotations

import logging
from pathlib import Path

from korrektor.adapters.gui.checkbox_reading_texts import NOTHING_TO_READ, TITLE, hand_points_question, reading_message, reading_status
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.sliced_run import SlicedRun
from korrektor.core.domain.checkbox_reading import plan_read_points
from korrektor.core.domain.checkbox_scoring import AnswerField, answer_fields_of
from korrektor.core.domain.print_layout import LayoutError
from korrektor.infrastructure.imaging.checkbox_detection import read_checkboxes
from korrektor.infrastructure.imaging.template_alignment import places_of, template_pages
from korrektor.infrastructure.pdf.student_page import student_page
from korrektor.infrastructure.repositories.template_copies import stored_template

from bw_gui.files import FileServiceError
from bw_gui.runtime import ui, widgets

_LOG = logging.getLogger(__name__)


class MainWindowCheckboxReadingMixin:
    """The button, the run and its outcome."""

    def _build_checkbox_reading_button(self) -> None:
        """The button beside the step switch (`_correction_step_frame`), packed there only when it applies."""
        self._checkbox_button = widgets.Button(self._correction_step_frame, text=TITLE, style="TButton", command=self._on_read_checkboxes)
        self._attach_hover_help(self._checkbox_button, label="Kreuze in den Ankreuzkästchen aller Abgaben lesen und als Punkte eintragen")
        self._checkbox_run: SlicedRun | None = None
        self._checkbox_unclear: dict[tuple[str, str, str], None] = {}  # (exam_id, student_id, code)

    def _refresh_checkbox_reading_button(self) -> None:
        """Shown in Schritt 1 while the exam has check boxes and its print copy; disabled while reading."""
        shown = self._correction_mode_active and not self._correction_in_results_step() and self._checkbox_source() is not None
        if shown and not self._checkbox_button.winfo_manager():
            self._checkbox_button.pack(side=ui.LEFT, padx=(8, 0))
        elif not shown and self._checkbox_button.winfo_manager():
            self._checkbox_button.pack_forget()
        self._checkbox_button.configure(state="disabled" if self._checkbox_run is not None else "normal")

    def _checkbox_source(self) -> tuple[Path, tuple[AnswerField, ...]] | None:
        """The copy of the print and its check boxes, ``None`` without either (damaged layout data: logged, none)."""
        exam = self._current_exam
        template = stored_template(exam) if exam is not None else None
        if template is None:
            return None
        try:
            fields = answer_fields_of(exam.catalog_link.layout)
        except LayoutError:
            _LOG.warning("Ankreuzkästchen der Lage unbrauchbar", exc_info=True)
            return None
        return (template, fields) if fields else None

    def _checkbox_notice(self) -> str:
        """The line under the header while the shown person's task is still to check after reading (``""`` else)."""
        student = self._current_correction_student()
        code, _max = self._selected_correction_task()
        exam = self._current_exam
        if student is None or exam is None or (exam.exam_id, student.student_id, code) not in self._checkbox_unclear:
            return ""
        if self._controller.load_saved_points(exam=exam, student_id=student.student_id, task_code=code) is not None:
            return ""  # the teacher has scored it meanwhile
        return f"{TITLE}: Bei {code} ist ein Kästchen unklar – bitte selbst prüfen."

    def _on_read_checkboxes(self) -> None:
        """Start reading (see the module docstring); a second press while reading does nothing."""
        source = self._checkbox_source()
        if self._checkbox_run is not None or self._current_exam is None:
            return
        if source is None:
            messagebox.showinfo(TITLE, NOTHING_TO_READ)
            return
        if not self._commit_points_if_possible():
            return
        template, fields = source
        self._checkbox_run = SlicedRun(
            self._correction_canvas,
            self._read_all_checkboxes(template, fields),
            on_progress=self._show_checkbox_progress,
            on_done=lambda outcome: self._finish_checkbox_reading(fields, outcome),
            on_failed=self._checkbox_reading_failed,
        )
        self._refresh_checkbox_reading_button()
        self._checkbox_run.start()

    def _read_all_checkboxes(self, template: Path, fields: tuple[AnswerField, ...]):
        """The generator of the run: Grundseiten of the copy, then every box of every person."""
        exam = self._current_exam
        page_of = places_of(template_pages(template))
        students = {student.student_id: student for student in exam.students}

        def scan_page(student_id: str, page: int):
            student, place = students[student_id], page_of.get(page)
            if place is None or not student.has_page(place):
                return None
            try:
                return student_page(self._correction_document(student.pdf_filename), student, place)
            except (FileServiceError, OSError, ValueError):
                return None  # a missing or short scan: those pages are named, the others are read

        return (yield from read_checkboxes(list(students), fields, self._pdf_documents.document(template), scan_page))

    def _show_checkbox_progress(self, progress) -> None:
        """Status line while reading; leaving the correction (or its Schritt 1) ends the run."""
        if not self._correction_mode_active or self._correction_in_results_step():
            self._cancel_checkbox_reading()
        else:
            self._status_var.set(f"{progress} (Esc bricht ab)")

    def _cancel_checkbox_reading(self) -> bool:
        """Esc: stop reading, nothing changes; ``True`` if it was running."""
        run, self._checkbox_run = self._checkbox_run, None
        if run is None:
            return False
        run.cancel()
        self._status_var.set(f"{TITLE} abgebrochen – nichts verändert")
        self._refresh_checkbox_reading_button()
        return True

    def _checkbox_reading_failed(self, exc: Exception) -> None:
        """Reading raised: nothing has changed, say so."""
        self._checkbox_run = None
        self._refresh_checkbox_reading_button()
        self._status_var.set(f"{TITLE} fehlgeschlagen – nichts verändert")
        messagebox.showerror(TITLE, f"Das Lesen ist fehlgeschlagen:\n{exc}\n\nEs wurde nichts verändert.")

    def _finish_checkbox_reading(self, fields: tuple[AnswerField, ...], outcome) -> None:
        """Plan against the exam as it is now, ask once about hand points, write one step, then at most one message."""
        self._checkbox_run = None
        self._refresh_checkbox_reading_button()
        exam = self._current_exam
        states, missing = outcome
        stored = self.deps.score_repository.load_scores(exam=exam)
        step = self.point_step()
        plan = plan_read_points(exam, exam.catalog_link.catalog, fields, states, missing, stored, step)
        names = {student.student_id: student.display_name for student in exam.students}
        entries = list(plan.new)
        if plan.hand:
            answer = messagebox.askyesnocancel(TITLE, hand_points_question(plan, names))
            if answer is None:
                self._status_var.set(f"{TITLE}: nichts übernommen")
                return
            if answer:
                entries += [(sid, code, points) for sid, code, points, _stored in plan.hand]
        if not self._controller.set_read_points_immediate(exam=exam, entries=entries):
            return
        self._checkbox_unclear = dict.fromkeys((exam.exam_id, sid, code) for sid, codes in plan.unclear.items() for code in codes)
        self._show_saved_points()
        self._refresh_correction_completion_controls()
        self._render_correction_preview()
        self._status_var.set(reading_status(len(entries), plan))
        if message := reading_message(plan, names, step):
            messagebox.showinfo(TITLE, message)
