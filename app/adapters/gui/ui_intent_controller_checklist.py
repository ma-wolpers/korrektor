"""Abhakeliste (Blattwerk addon): scoring mode per exam and ticking expectations, each one undo step."""

from __future__ import annotations

from app.adapters.gui.dialog_services import messagebox
from app.core.domain.blattwerk_catalog import points_text
from app.core.domain.expectation_scoring import awarded, checklist_problem
from app.core.domain.models import SCORING_CHECKLIST, SCORING_POINTS, ExamProject


class UiIntentControllerChecklistMixin:
    """Scoring with ticked expectations; points stay in the score CSV, written only via `_write_score_csv`.

    A tick changes the exam (``expectation_ticks``) and the score CSV
    together and is undone together (`_record_score_action`). The ticks are
    the reason, the CSV value is the score every other view reads - it is
    always recomputed from all ticks (`expectation_scoring.awarded`), never
    adjusted incrementally.
    """

    def set_scoring_mode_immediate(self, *, exam: ExamProject, mode: str) -> ExamProject | None:
        """Switch the exam between points field (`SCORING_POINTS`) and Abhakeliste (`SCORING_CHECKLIST`); one undo step.

        Changes no score and no tick: switching back to the points field
        keeps the ticks (they are dropped only when points are typed by hand).
        Returns the reloaded exam, ``None`` if saving failed (message shown).
        """
        if mode not in (SCORING_POINTS, SCORING_CHECKLIST):
            raise ValueError(f"unknown scoring mode: {mode!r}")
        if exam.scoring_mode == mode:
            return exam
        before_payload = exam.to_dict()
        previous = exam.scoring_mode
        exam.scoring_mode = mode
        exam_file = self._save_exam_guarded(exam)
        if exam_file is None:
            exam.scoring_mode = previous
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        description = "Abhakeliste eingeschaltet" if mode == SCORING_CHECKLIST else "Abhakeliste ausgeschaltet"
        self._record_exam_payload_action(
            description=description, exam_id=updated.exam_id, before_payload=before_payload, after_payload=updated.to_dict()
        )
        self._app.set_status(description)
        return updated

    def toggle_expectation_immediate(self, *, exam: ExamProject, student_id: str, task_code: str, index: int) -> ExamProject | None:
        """Tick or untick expectation ``index`` (manifest index) of ``task_code`` for one person; one undo step.

        Recomputes the person's points from all ticks and writes them to the
        score CSV (an emptied list stays as a deliberate 0 - "unscored" is
        only a person without any tick entry). Refused with a message if the
        Abhakeliste cannot score this task (`checklist_problem`) or the input
        is unknown. Returns the reloaded exam or ``None``.
        """
        code = task_code.strip().upper()
        task = next((item for item in exam.tasks if item.code == code), None)
        entry = exam.blattwerk.catalog.task(code) if exam.blattwerk is not None else None
        if task is None or entry is None or student_id not in {student.student_id for student in exam.students}:
            messagebox.showerror("Abhakeliste", f"{code} lässt sich hier nicht abhaken (Aufgabe oder Person unbekannt).")
            return None
        problem = checklist_problem(entry, task.max_points)
        if problem is not None:
            messagebox.showinfo("Abhakeliste", problem)
            return None
        if index not in {item.index for item in entry.expectations if item.points is not None}:
            messagebox.showerror("Abhakeliste", f"{code} hat keine abhakbare Erwartung mit der Nummer {index}.")
            return None

        ticks = set(exam.expectation_ticks.get(student_id, {}).get(code, []))
        ticked = index not in ticks
        ticks.symmetric_difference_update({index})
        points = awarded(entry.expectations, ticks, task.max_points)
        before_payload = exam.to_dict()
        exam.expectation_ticks.setdefault(student_id, {})[code] = sorted(ticks)
        exam_file = self._save_exam_guarded(exam)
        if exam_file is None:
            exam.expectation_ticks = ExamProject.from_dict(before_payload).expectation_ticks
            return None
        score_file, before_csv, after_csv = self._write_score_csv(
            exam=exam, student_id=student_id, task_code=code, points=float(points), max_points=task.max_points
        )
        updated = self._deps.exam_repository.load_exam(exam_file)
        self._record_score_action(
            description=f"{'Erwartung abgehakt' if ticked else 'Häkchen entfernt'}: {code}",
            score_file=score_file,
            csv_texts=(before_csv, after_csv),
            exam_payloads=(exam_file, before_payload, updated.to_dict()),
        )
        self._app.set_status(f"{code}: {points_text(points)} P aus der Abhakeliste")
        return updated
