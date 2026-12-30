"""Points read from check boxes ("Kreuze lesen", Schulpilot Stufe 2.12): written as one undo step."""

from __future__ import annotations

from collections.abc import Sequence

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.checkbox_reading import ReadPoints
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.score_rules import points_error
from korrektor.core.domain.step_place import StepPlace


class UiIntentControllerCheckboxesMixin:
    """The write path of "Kreuze lesen"; deciding what to write is `checkbox_reading.plan_read_points`."""

    def set_read_points_immediate(self, *, exam: ExamProject, entries: Sequence[ReadPoints]) -> bool:
        """Store points read from check boxes for many people and codes as **one** undo step.

        The caller passes only what may be written (`plan_read_points`: tasks of the
        exam, nobody "fertig", hand points only after the teacher said so). Every
        value is checked against its task's maximum first (all or nothing). Points
        from the boxes win over Abhakeliste ticks of the same person and code, as
        points typed by hand do (`_drop_ticks`), in the same step. "Fertig" is never
        set.

        Returns:
            ``True`` if written (or nothing to write), ``False`` if refused or saving the exam failed (the user
            was told; the score file is as before).
        """
        if not entries:
            return True
        tasks = {task.code: task for task in exam.tasks}
        for student_id, code, points in entries:
            task = tasks.get(code)
            problem = "unbekannte Aufgabe" if task is None else points_error(float(points), task.max_points, code)
            if problem is not None:
                messagebox.showerror("Kreuze nicht übernommen", f"{code}: {problem}")
                return False
        score_file, before_csv, after_csv = self._write_scores_csv(
            exam=exam, entries=[(sid, code, float(points), tasks[code].max_points) for sid, code, points in entries]
        )
        payloads = None
        before_payload = exam.to_dict()
        if self._drop_ticks(exam, [(sid, code) for sid, code, _points in entries]):
            exam_file = self._save_exam_guarded(exam)
            if exam_file is None:
                exam.expectation_ticks = ExamProject.from_dict(before_payload).expectation_ticks
                self._restore_bytes(score_file, before_csv)
                return False
            payloads = (exam_file, before_payload, exam.to_dict())
        if before_csv != after_csv or payloads is not None:
            self._record_score_action(
                description="Kreuze gelesen",
                score_file=score_file,
                csv_snapshots=(before_csv, after_csv),
                exam_payloads=payloads,
                place=StepPlace(exam.exam_id, tuple(dict.fromkeys(sid for sid, _c, _p in entries)), tuple(dict.fromkeys(c for _s, c, _p in entries))),
            )
        return True
