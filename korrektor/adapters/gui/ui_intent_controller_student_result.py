from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from bw_gui.files import BatchItem

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.export_feedback import batch_rejection_text, failed_item_texts, warn_if_not_opened, written_owners
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.student_absence import student_absence
from korrektor.core.domain.student_result import StudentResult, compute_student_result
from korrektor.infrastructure.export_service import export_batch_through_service
from korrektor.infrastructure.repositories.file_utils import sanitize_filename_stem


class UiIntentControllerStudentResultMixin:
    """Read-only Auswertungs-Abfrage (Meilenstein 5): kein Exam-Mutator, keine HistoryAction.

    Resolves the plain-data inputs `compute_student_result` needs
    (`korrektor/core/domain/student_result.py`) from an `ExamProject` plus its
    already-loaded scores, once per call - callers computing results for
    several/all students should load `scores` once (`load_scores_for_exam`)
    and pass it in rather than re-reading the CSV per student.
    """

    def compute_student_result_for_exam(
        self, *, exam: ExamProject, student_id: str, scores: dict[str, dict[str, float]]
    ) -> StudentResult | None:
        student = next((item for item in exam.students if item.student_id == student_id), None)
        if student is None:
            return None
        all_tasks = list(exam.tasks)
        points = scores.get(student_id, {})
        return compute_student_result(
            student_id=student.student_id,
            display_name=student.display_name,
            scores_by_task=points,
            all_tasks=all_tasks,
            categories=exam.task_categories,
            category_assignments=exam.task_category_assignments,
            grading_scale_snapshot=exam.grading_scale_snapshot,
            course_grade=exam.course_grades.entry_for(student_id) if exam.course_grades is not None else None,
            absence=student_absence(exam, student, points),
        )

    def export_student_results(
        self,
        *,
        exam: ExamProject,
        student_ids: list[str],
        scores: dict[str, dict[str, float]],
        chart_type: str,
        chart_scope: str,
        output_dir: Path,
        file_extension: str,
    ) -> tuple[list[str], list[str]] | None:
        """Export one report file per selected student (Meilenstein 7) through the export service.

        Returns `(exported_display_names, failed_texts)` so the caller can
        report a precise summary; `None` if nothing was written because a
        target file exists already or two people get the same file name
        (message shown here - never a silent overwrite, user decision
        2026-12-20, same rule as the batch export). One student's file
        failing after that check does not stop the others; a person
        without a computable result is left out, one whose name gives no
        valid file name is listed as failed. With "PDFs nach dem Export
        automatisch öffnen" a PDF export opens the folder afterwards.
        """
        failed: list[str] = []
        items: list[BatchItem] = []
        owners: list[tuple[Path, str]] = []
        for student_id in student_ids:
            result = self.compute_student_result_for_exam(exam=exam, student_id=student_id, scores=scores)
            if result is None:
                continue
            stem = sanitize_filename_stem(result.display_name, replace_spaces_with=None)
            if stem is None:
                failed.append(f"{result.display_name}: kein gültiger Dateiname ableitbar")
                continue
            name = f"{stem}.{file_extension}"
            items.append(BatchItem(name, self._student_result_writer(result, chart_type, chart_scope)))
            owners.append((output_dir / name, result.display_name))
        if not items:
            return [], failed
        export = export_batch_through_service(file_extension, output_dir, items)
        rejection = batch_rejection_text(export, owners)
        if rejection is not None:
            messagebox.showerror("Export nicht möglich", rejection)
            return None
        warn_if_not_opened(export)
        owner_by_target = dict(owners)
        return written_owners(export, owner_by_target), failed + failed_item_texts(export, owner_by_target)

    def _student_result_writer(self, result: StudentResult, chart_type: str, chart_scope: str) -> Callable[[Path], None]:
        """Writer of one report file: the use case renders the report into the service's temp path."""

        def write(temp: Path) -> None:
            self._deps.export_student_result_usecase.execute(
                result=result, chart_type=chart_type, chart_scope=chart_scope, output_path=temp
            )

        return write
