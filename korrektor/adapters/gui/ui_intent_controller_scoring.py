from __future__ import annotations

import csv
import io
from pathlib import Path

from bw_gui.files import query, read_bytes

from korrektor.adapters.gui.dialog_services import filedialog, messagebox
from korrektor.adapters.gui.export_feedback import show_export_result
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.score_rules import points_error
from korrektor.core.domain.step_place import StepPlace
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
        Otherwise the points must lie between 0 and the task's maximum (`points_error`).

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
            problem = points_error(points, task.max_points if task is not None else max_points, task_code.strip().upper())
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
                    del exam.expectation_ticks[student_id][code]
                    if not exam.expectation_ticks[student_id]:
                        del exam.expectation_ticks[student_id]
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
    def _score_file(exam: ExamProject) -> Path:
        """The score CSV of ``exam`` (may not exist yet)."""
        return Path(exam.folder_path) / SCORES_FILENAME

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

    def load_saved_comment(self, *, exam: ExamProject, student_id: str, task_code: str) -> str | None:
        normalized_task = task_code.strip().upper()
        if not normalized_task:
            return None
        return exam.task_comments.get(student_id, {}).get(normalized_task)

    def set_task_comment_immediate(
        self,
        *,
        exam: ExamProject,
        student_id: str,
        task_code: str,
        comment_text: str,
    ) -> ExamProject | None:
        normalized_task = task_code.strip().upper()
        if not normalized_task:
            messagebox.showerror("Ungültige Eingabe", "Aufgabencode fehlt.")
            return None

        if student_id not in {student.student_id for student in exam.students}:
            messagebox.showerror("Ungültige Eingabe", "Unbekannte Person für Aufgabenkommentar.")
            return None

        valid_tasks = self._existing_task_codes(exam)
        if normalized_task not in valid_tasks:
            messagebox.showerror("Unbekannte Aufgabe", f"Aufgabe {normalized_task} existiert nicht.")
            return None

        normalized_comment = comment_text.strip()
        current_comment = exam.task_comments.get(student_id, {}).get(normalized_task, "")
        if current_comment == normalized_comment:
            return exam

        before_payload = exam.to_dict()

        if normalized_comment:
            by_student = exam.task_comments.setdefault(student_id, {})
            by_student[normalized_task] = normalized_comment
        else:
            by_student = exam.task_comments.get(student_id)
            if by_student is not None and normalized_task in by_student:
                del by_student[normalized_task]
                if not by_student:
                    del exam.task_comments[student_id]

        exam_file = self._save_exam_guarded(exam)
        if exam_file is None:
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        self._record_exam_payload_action(
            description=f"Aufgabenkommentar {'gesetzt' if normalized_comment else 'entfernt'}",
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=updated.to_dict(),
            place=StepPlace(updated.exam_id, (student_id,), (normalized_task,)),
        )
        self.refresh_exam_overview()
        self._app.set_status(
            f"Kommentar gespeichert: {normalized_task}"
            if normalized_comment
            else f"Kommentar entfernt: {normalized_task}"
        )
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
