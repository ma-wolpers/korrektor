from __future__ import annotations

import csv
import io
from pathlib import Path

from bw_gui.files import query, read_bytes

from korrektor.adapters.gui.dialog_services import filedialog, messagebox
from korrektor.adapters.gui.export_feedback import show_export_result
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.score_rules import points_error, step_error
from korrektor.core.domain.step_place import StepPlace
from korrektor.core.domain.task_notes import TaskNote, texts_for_class
from korrektor.infrastructure.export_service import export_file_through_service
from korrektor.infrastructure.repositories.csv_score_export_repository import score_export_filename
from korrektor.infrastructure.repositories.csv_score_repository import SCORES_FILENAME


def _score_step_name(*, changed: bool, points: float | None, finishes: bool) -> str:
    """What the undo step of `save_score_immediate` is called."""
    if finishes:
        return "Punkte gesetzt und fertig" if changed else "Als fertig markiert"
    return "Punkte entfernt" if points is None else "Punkte gesetzt"


class UiIntentControllerScoringMixin:
    def save_score_immediate(
        self,
        *,
        exam: ExamProject,
        student_id: str,
        task_code: str,
        points_text: str,
        max_points_text: str,
        finish: bool = False,
    ) -> bool:
        """The one write path for points: validate, write the CSV, one undo step if it changed.

        An **empty** points field means "unscored": a stored value is deleted (undoable),
        and if none is stored nothing happens - it is never saved as 0 (rule "unscored is
        never a silent 0"; this runs on every task/person switch of the correction).
        Otherwise the points must lie between 0 and the task's maximum (`points_error`)
        and, when they change, on the user's smallest point step (`_step_problem`).

        Points typed by hand win over the Abhakeliste (user decision): if the
        value really changed and the person has ticks for this task, the
        ticks are dropped in the **same** undo step (`_record_score_action`),
        so ticks and points never disagree. An unchanged value (e.g. the
        commit on every switch) keeps them.

        ``finish``: if there are points, the person is also marked as finished
        for this task (a task of the exam), in the same undo step.
        """
        if not task_code.strip():
            messagebox.showinfo("Hinweis", "Bitte zuerst einen Aufgaben-Code eintragen, z. B. A1.")
            return False

        try:
            points = float(points_text.replace(",", ".")) if points_text.strip() else None
            max_points = float(max_points_text.replace(",", ".")) if max_points_text.strip() else 0.0
        except ValueError:
            messagebox.showerror("Ungültige Eingabe", "Punkte und Max-Punkte müssen Zahlen sein.")
            return False

        if points is not None:
            # The task's own maximum is authoritative; the passed max only stands in for a
            # code that is not (yet) a task of the exam (the free-form points form).
            task = next((item for item in exam.tasks if item.code == task_code.strip().upper()), None)
            limit = task.max_points if task is not None else max_points
            code = task_code.strip().upper()
            problem = points_error(points, limit, code) or self._step_problem(exam, student_id, code, points, limit)
            if problem is not None:
                messagebox.showerror("Punkte nicht gespeichert", problem)
                return False

        score_file, before_csv, after_csv = self._write_score_csv(
            exam=exam, student_id=student_id, task_code=task_code.strip(), points=points, max_points=max_points
        )
        code = task_code.strip().upper()
        changed = before_csv != after_csv
        dropped = changed and code in exam.expectation_ticks.get(student_id, {})
        finishes = finish and points is not None and not self.is_person_task_finished(exam=exam, student_id=student_id, task_code=code)
        if changed or finishes:
            payloads = None
            if dropped or finishes:
                before_payload = exam.to_dict()
                if dropped:
                    self._drop_ticks(exam, [(student_id, code)])
                if finishes:
                    self._put_finished(exam, [student_id], [code], True)
                exam_file = self._save_exam_guarded(exam)
                if exam_file is None:
                    before = ExamProject.from_dict(before_payload)
                    exam.expectation_ticks, exam.person_task_completions = before.expectation_ticks, before.person_task_completions
                    self._restore_bytes(score_file, before_csv)
                    return False
                payloads = (exam_file, before_payload, exam.to_dict())
            self._record_score_action(
                description=_score_step_name(changed=changed, points=points, finishes=finishes),
                score_file=score_file,
                csv_snapshots=(before_csv, after_csv),
                exam_payloads=payloads,
                place=StepPlace(exam.exam_id, (student_id,), (code,)),
            )
        if finishes:
            self.refresh_exam_overview()
        if dropped:
            self._app.set_status(f"Punkte von Hand gespeichert – die Häkchen der Abhakeliste für {task_code.strip().upper()} sind verworfen")
        elif points is not None:
            self._app.set_status("Punkte sofort gespeichert")
        elif changed:
            self._app.set_status(f"Punkte entfernt: {task_code.strip()} ist wieder unbewertet")
        return True

    @staticmethod
    def _drop_ticks(exam: ExamProject, pairs: list[tuple[str, str]]) -> bool:
        """Remove the Abhakeliste ticks of these ``(student_id, code)`` pairs in place; ``True`` if any were there.

        The one rule "points from elsewhere win over the ticks" (typed by hand,
        `save_score_immediate`; read from check boxes, `set_read_points_immediate`).
        The caller saves the exam in the same undo step as the points.
        """
        dropped = False
        for student_id, code in pairs:
            ticks = exam.expectation_ticks.get(student_id, {})
            if code in ticks:
                del ticks[code]
                dropped = True
                if not ticks:
                    del exam.expectation_ticks[student_id]
        return dropped

    @staticmethod
    def _score_file(exam: ExamProject) -> Path:
        """The score CSV of ``exam`` (may not exist yet)."""
        return Path(exam.folder_path) / SCORES_FILENAME

    def _step_problem(self, exam: ExamProject, student_id: str, code: str, points: float, max_points: float) -> str | None:
        """Why typed ``points`` miss the smallest point step (`step_error`), or ``None``.

        A value that is stored already passes: the commit on every task/person switch
        writes the unchanged field, and points from before the setting (or read and
        ticked ones) must not turn into an error on every switch. An unreadable stored
        step is a problem too, never silently the default (`MainWindowPointStepMixin.point_step`).
        """
        try:
            problem = step_error(points, self._app.point_step(), max_points, code)
        except ValueError as error:
            problem = f"{error} Bitte unter Einstellungen → Bewertung einen Schritt wählen."
        if problem is None:
            return None
        before = self._deps.score_repository.load_scores(exam=exam).get(student_id, {}).get(code)
        return None if before is not None and abs(before - points) < 1e-9 else problem

    def _write_score_csv(
        self, *, exam: ExamProject, student_id: str, task_code: str, points: float | None, max_points: float
    ) -> tuple[Path, bytes | None, bytes | None]:
        """Write one value (``None`` = unscored) through the use case; returns the file and its bytes before/after."""
        return self._write_scores_csv(exam=exam, entries=[(student_id, task_code, points, max_points)])

    def _write_scores_csv(
        self, *, exam: ExamProject, entries: list[tuple[str, str, float | None, float]]
    ) -> tuple[Path, bytes | None, bytes | None]:
        """Write several values ``(student_id, task_code, points, max_points)`` through the use case.

        The one write path for the score CSV (`_write_score_csv` is the
        one-value case). Returns the file and its exact bytes before the first and
        after the last value, so a caller records all of them as **one** undo
        step (`_record_score_action`) - e.g. one expectation ticked for many
        people at once.
        """
        score_file = self._score_file(exam)
        before_csv = self._read_bytes_or_none(score_file)
        for student_id, task_code, points, max_points in entries:
            self._deps.save_score_usecase.execute(
                exam=exam, student_id=student_id, task_code=task_code, points=points, max_points=max_points
            )
        return score_file, before_csv, self._read_bytes_or_none(score_file)

    def _record_score_action(
        self,
        *,
        description: str,
        score_file: Path,
        csv_snapshots: tuple[bytes | None, bytes | None],
        exam_payloads: tuple[Path, dict, dict] | None = None,
        first: StepPart | None = None,
        place: StepPlace | None = None,
    ) -> None:
        """One undo step for a score change and, optionally, the exam snapshot changed with it (Abhakeliste ticks).

        ``csv_snapshots`` = the score file's bytes before/after (``None`` = no
        file), restored byte for byte, ``exam_payloads`` =
        ``(exam_file, before, after)``. Undo and redo always restore both
        together, so a tick and the points computed from it (or points typed
        by hand and the ticks they dropped) can never be undone separately.
        ``first`` runs before them and may refuse the step (`StepPart.before`).
        ``place`` is where the correction made it (`HistoryAction.place`), ``None``
        for changes from elsewhere (new Blattwerk catalog).
        """
        before_csv, after_csv = csv_snapshots

        def _undo() -> None:
            self._restore_bytes(score_file, before_csv)
            if exam_payloads is not None:
                self._write_exam_payload(exam_payloads[0], exam_payloads[1])

        def _redo() -> None:
            self._restore_bytes(score_file, after_csv)
            if exam_payloads is not None:
                self._write_exam_payload(exam_payloads[0], exam_payloads[2])

        step = StepPart(undo=_undo, redo=_redo)
        if first is not None:
            step = first.before(step)
        self._record_history_action(description=description, undo=step.undo, redo=step.redo, place=place)

    def load_saved_points(self, *, exam: ExamProject, student_id: str, task_code: str) -> str | None:
        """The stored points text of one person and task, or ``None`` (no file, no value, unreadable)."""
        score_file = self._score_file(exam)
        if not query.exists(score_file):
            return None

        points_col = f"{task_code.strip()}_points"
        try:
            reader = csv.DictReader(io.StringIO(read_bytes(score_file).decode("utf-8"), newline=""))
            for row in reader:
                if row.get("student_id", "").strip() != student_id:
                    continue
                raw_points = str(row.get(points_col, "") or "").strip()
                return raw_points or None
        except Exception:
            return None
        return None

    def set_task_note_immediate(self, *, exam: ExamProject, task_code: str, note: TaskNote) -> ExamProject | None:
        """Store the note on a whole task (a note without text removes it) as one undo step.

        Returns:
            The saved exam, ``exam`` itself if nothing changed, ``None`` if the task is unknown or
            saving failed (the user was told; ``exam`` is as before).
        """
        if task_code not in self._existing_task_codes(exam):
            messagebox.showerror("Unbekannte Aufgabe", f"Aufgabe {task_code} existiert nicht.")
            return None
        earlier = exam.task_notes
        if earlier.get(task_code, TaskNote()) == note:
            return exam
        before_payload = exam.to_dict()
        exam.task_notes = {**earlier, task_code: note} if note.text else {code: old for code, old in earlier.items() if code != task_code}
        exam_file = self._save_exam_guarded(exam)
        if exam_file is None:
            exam.task_notes = earlier
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        done = "Notiz zur Aufgabe " + ("gespeichert" if note.text else "entfernt")
        self._record_exam_payload_action(
            description=done, exam_id=updated.exam_id, before_payload=before_payload, after_payload=updated.to_dict(),
            place=StepPlace(updated.exam_id, (), (task_code,)),
        )
        self.refresh_exam_overview()
        outdated = texts_for_class(earlier) != texts_for_class(updated.task_notes) and any(student.stats_report_appended for student in updated.students)
        hint = ". Angehängte Feedbackseiten ändern sich erst mit „Feedbackseite anhängen/aktualisieren“ in der Auswertung" if outdated else ""
        self._app.set_status(f"{done}: {task_code}{hint}")
        return updated

    def export_scores_for_exam(self, *, exam: ExamProject) -> bool:
        output_path_raw = filedialog.asksaveasfilename(
            title="Punkte exportieren",
            defaultextension=".csv",
            filetypes=[("CSV-Dateien", "*.csv"), ("Alle Dateien", "*.*")],
            initialdir=str(Path(exam.folder_path)),
            initialfile=score_export_filename(exam),
        )
        if not output_path_raw:
            return False

        output_path = Path(output_path_raw)
        result = export_file_through_service(
            "csv", output_path, lambda temp: self._deps.export_scores_usecase.execute(exam=exam, output_csv=temp)
        )
        return show_export_result(
            result,
            output_path,
            failure_title="Export fehlgeschlagen",
            on_success=lambda published: self._app.set_status(f"Punkte exportiert: {published.name}"),
        )

    def load_scores_for_exam(self, *, exam: ExamProject) -> dict[str, dict[str, float]]:
        """Load every recorded points value for `exam`, keyed by student_id then task_code.

        Thin pass-through to the score repository, used by the Supersymbol
        filter to evaluate a points condition across all students at once.
        """
        return self._deps.score_repository.load_scores(exam=exam)
