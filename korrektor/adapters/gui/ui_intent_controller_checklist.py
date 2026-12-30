"""Abhakeliste (Blattwerk addon): scoring mode per exam and ticking expectations, each one undo step."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.grading_catalog import CatalogTask, points_text
from korrektor.core.domain.expectation_scoring import awarded, checklist_problem, is_counted, max_count, with_count
from korrektor.core.domain.models import SCORING_CHECKLIST, SCORING_POINTS, ExamProject, TaskDefinition
from korrektor.core.domain.step_place import StepPlace


_TICK_DESCRIPTIONS = {True: "Erwartung abgehakt", False: "Häkchen entfernt"}
"""Undo step of a tick set or removed; for whom and in which task is said by its `StepPlace`."""


@dataclass(frozen=True)
class BulkTickResult:
    """What `set_expectation_for_persons_immediate` did: people changed, people skipped for points typed by hand."""

    changed: int
    skipped_hand_points: int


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
        """Tick or untick expectation ``index`` (catalog index) of ``task_code`` for one person; one undo step.

        Recomputes the person's points from all ticks and writes them to the
        score CSV (an emptied list stays as a deliberate 0 - "unscored" is
        only a person without any tick entry). Refused with a message if the
        Abhakeliste cannot score this task (`checklist_problem`) or the input
        is unknown. Returns the reloaded exam or ``None``. Shares checking and
        saving with `set_expectation_for_persons_immediate`.
        """
        target = self._checklist_target(exam=exam, task_code=task_code, index=index, student_ids=[student_id])
        if target is None:
            return None
        task, entry = target
        stored = exam.expectation_ticks.get(student_id, {}).get(task.code, [])
        ticked = index not in stored
        return self._save_person_ticks(
            exam=exam, task=task, entry=entry, student_id=student_id, ticks=with_count(stored, index, int(ticked)),
            description=_TICK_DESCRIPTIONS[ticked],
        )

    def set_expectation_count_immediate(
        self, *, exam: ExamProject, student_id: str, task_code: str, index: int, count: int
    ) -> ExamProject | None:
        """Set how often a counted deduction ("Abzug je Fehler") applies to one person; one undo step.

        Only for `is_counted` expectations and ``0 <= count <= max_count``
        (refused with a message otherwise); points are recomputed from all
        ticks as for a tick. Returns the reloaded exam or ``None``.
        """
        target = self._checklist_target(exam=exam, task_code=task_code, index=index, student_ids=[student_id])
        if target is None:
            return None
        task, entry = target
        item = next(expectation for expectation in entry.expectations if expectation.index == index)
        if not is_counted(item) or not 0 <= count <= max_count(item, task.max_points):
            messagebox.showerror("Abhakeliste", f"{task.code}: Dieser Abzug lässt sich nicht {count}-mal zählen.")
            return None
        stored = exam.expectation_ticks.get(student_id, {}).get(task.code, [])
        return self._save_person_ticks(
            exam=exam, task=task, entry=entry, student_id=student_id, ticks=with_count(stored, index, count),
            description=f"Abzug {count}× gezählt",
        )

    def _save_person_ticks(
        self, *, exam: ExamProject, task: TaskDefinition, entry: CatalogTask, student_id: str, ticks: list[int], description: str
    ) -> ExamProject | None:
        """One person's new ticks through `_save_ticks`, then the status line with the resulting points."""
        updated = self._save_ticks(exam=exam, task=task, entry=entry, new_ticks={student_id: ticks}, description=description)
        if updated is not None:
            points = awarded(entry.expectations, ticks, task.max_points)
            self._app.set_status(f"{task.code}: {points_text(points)} P aus der Abhakeliste")
        return updated

    def set_expectation_for_persons_immediate(
        self, *, exam: ExamProject, student_ids: Sequence[str], task_code: str, index: int, ticked: bool
    ) -> tuple[ExamProject | None, BulkTickResult]:
        """Tick (``ticked=True``) or untick expectation ``index`` for several people at once; one undo step.

        The caller passes only people it may change (the GUI leaves out
        finished ones). Skipped, and counted in the result:

        * people whose tick does not change (already ticked / not ticked);
        * when ticking: people with **points typed by hand** for this task
          (a stored value but no tick list) - their points are never silently
          replaced by a value computed from one tick.

        All-or-nothing checks as in `toggle_expectation_immediate` (an unknown
        person refuses the whole call). Nothing to change -> the unchanged exam
        and no undo step. Returns ``(reloaded exam or None, result)``; the
        caller writes the status line (it knows the finished ones it left out).
        """
        target = self._checklist_target(exam=exam, task_code=task_code, index=index, student_ids=student_ids)
        if target is None:
            return None, BulkTickResult(changed=0, skipped_hand_points=0)
        task, entry = target
        scores = self._deps.score_repository.load_scores(exam=exam) if ticked else {}
        new_ticks: dict[str, list[int]] = {}
        hand = 0
        for student_id in dict.fromkeys(student_ids):
            stored = exam.expectation_ticks.get(student_id, {})
            ticks = stored.get(task.code, [])
            if (index in ticks) == ticked:
                continue
            if ticked and task.code not in stored and task.code in scores.get(student_id, {}):
                hand += 1
                continue
            new_ticks[student_id] = with_count(ticks, index, int(ticked))
        result = BulkTickResult(changed=len(new_ticks), skipped_hand_points=hand)
        if not new_ticks:
            return exam, result
        return self._save_ticks(exam=exam, task=task, entry=entry, new_ticks=new_ticks, description=_TICK_DESCRIPTIONS[ticked]), result

    def _checklist_target(
        self, *, exam: ExamProject, task_code: str, index: int, student_ids: Sequence[str]
    ) -> tuple[TaskDefinition, CatalogTask] | None:
        """Check a tick request once for every caller; ``(task, catalog entry)`` or ``None`` (message shown).

        Refuses an unknown task or person, a task the Abhakeliste cannot score
        (`checklist_problem`) and an index without points.
        """
        code = task_code.strip().upper()
        task = next((item for item in exam.tasks if item.code == code), None)
        entry = exam.catalog_link.catalog.task(code) if exam.catalog_link is not None else None
        known = {student.student_id for student in exam.students}
        if task is None or entry is None or not student_ids or any(student_id not in known for student_id in student_ids):
            messagebox.showerror("Abhakeliste", f"{code} lässt sich hier nicht abhaken (Aufgabe oder Person unbekannt).")
            return None
        problem = checklist_problem(entry, task.max_points)
        if problem is not None:
            messagebox.showinfo("Abhakeliste", problem)
            return None
        if index not in {item.index for item in entry.expectations if item.points is not None}:
            messagebox.showerror("Abhakeliste", f"{code} hat keine abhakbare Erwartung mit der Nummer {index}.")
            return None
        return task, entry

    def _save_ticks(
        self, *, exam: ExamProject, task: TaskDefinition, entry: CatalogTask, new_ticks: dict[str, list[int]], description: str
    ) -> ExamProject | None:
        """Store the new tick sets and the points computed from them as one undo step; the reloaded exam or ``None``.

        Exam first (rolled back in memory if saving fails), then every
        person's points through `_write_scores_csv` - always recomputed from
        all ticks (`awarded`), never adjusted - and one `_record_score_action`
        covering the CSV and the exam snapshot.
        """
        before_payload = exam.to_dict()
        for student_id, ticks in new_ticks.items():
            exam.expectation_ticks.setdefault(student_id, {})[task.code] = sorted(ticks)
        exam_file = self._save_exam_guarded(exam)
        if exam_file is None:
            exam.expectation_ticks = ExamProject.from_dict(before_payload).expectation_ticks
            return None
        entries = [
            (student_id, task.code, float(awarded(entry.expectations, ticks, task.max_points)), task.max_points)
            for student_id, ticks in new_ticks.items()
        ]
        score_file, before_csv, after_csv = self._write_scores_csv(exam=exam, entries=entries)
        updated = self._deps.exam_repository.load_exam(exam_file)
        self._record_score_action(
            description=description,
            score_file=score_file,
            csv_snapshots=(before_csv, after_csv),
            exam_payloads=(exam_file, before_payload, updated.to_dict()),
            place=StepPlace(updated.exam_id, tuple(new_ticks), (task.code,)),
        )
        return updated
