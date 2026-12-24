"""Read-only class evaluation queries for the "Auswertung" window (no mutation, no HistoryAction).

Resolves the plain inputs of ``korrektor/core/domain/exam_evaluation.py`` and
``korrektor/core/domain/symbol_usage.py`` from an ``ExamProject`` plus its already-loaded scores.
Per-person results come from ``compute_student_result_for_exam`` - the one definition of
a person's totals, categories and grade - so the class overview can never disagree with
the per-person view.
"""

from __future__ import annotations

from pathlib import Path

from korrektor.adapters.gui.dialog_services import filedialog, messagebox
from korrektor.adapters.gui.export_feedback import show_export_result
from korrektor.core.domain.exam_evaluation import ExamEvaluation, compute_exam_evaluation
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.symbol_usage import SymbolUsage, symbols_for_task, used_symbols
from korrektor.infrastructure.export_service import export_file_through_service


class UiIntentControllerExamEvaluationMixin:
    """Class-wide evaluation and symbol usage of the current exam."""

    def compute_exam_evaluation_for_exam(self, *, exam: ExamProject, scores: dict[str, dict[str, float]]) -> ExamEvaluation:
        """Overview data for ``exam``: one ``StudentResult`` per person (``exam.students`` order) plus statistics.

        Args:
            exam: The open exam.
            scores: ``load_scores_for_exam`` result, loaded once per window refresh.
        """
        results = []
        for student in exam.students:
            result = self.compute_student_result_for_exam(exam=exam, student_id=student.student_id, scores=scores)
            if result is not None:
                results.append(result)
        return compute_exam_evaluation(results, exam.tasks, exam.person_task_completions, exam.grading_scale_snapshot)

    def used_symbols_for_exam(self, *, exam: ExamProject) -> list[SymbolUsage]:
        """Every symbol used in at least one current submission (see ``symbol_usage.used_symbols``)."""
        return used_symbols(
            exam.pdf_annotations,
            [student.pdf_filename for student in exam.students],
            [task.code for task in exam.tasks],
        )

    def frequent_symbols_for_task(self, *, exam: ExamProject, task_code: str, limit: int = 5) -> list[SymbolUsage]:
        """The ``limit`` most frequent symbols of ``task_code`` (see ``symbol_usage.symbols_for_task``)."""
        return symbols_for_task(exam.pdf_annotations, [student.pdf_filename for student in exam.students], task_code, limit)

    def export_symbol_legend_for_exam(self, *, exam: ExamProject, color_hex: str) -> Path | None:
        """Ask for a PDF/PNG file and write the legend of the symbols used in ``exam`` (read-only, no undo).

        Without any used symbol nothing is exported (hint instead). Returns the written path,
        or ``None`` (no symbols, dialog cancelled, or an error - which is reported).
        """
        usages = self.used_symbols_for_exam(exam=exam)
        if not usages:
            messagebox.showinfo("Symbol-Legende", "In dieser Klausur wurden noch keine Symbole gesetzt.")
            return None
        stem = f"Symbol-Legende_{exam.exam_name}".strip("_ ") if exam.exam_name.strip() else "Symbol-Legende"
        raw = filedialog.asksaveasfilename(
            title="Symbol-Legende exportieren",
            defaultextension=".pdf",
            filetypes=[("PDF", "*.pdf"), ("PNG-Bild", "*.png")],
            initialdir=str(Path(exam.folder_path)),
            initialfile=f"{stem}.pdf",
        )
        if not raw:
            return None
        output_path = Path(raw)

        def write(temp: Path) -> None:
            self._deps.export_symbol_legend_usecase.execute(
                entries=usages, title=exam.exam_name or "Klausur", color_hex=color_hex, output_path=temp
            )

        kind = "png" if output_path.suffix.lower() == ".png" else "pdf"  # the renderer chooses by the same rule
        result = export_file_through_service(kind, output_path, write)
        written: list[Path] = []

        def on_success(published: Path) -> None:
            written.append(published)
            self._app.set_status(f"Symbol-Legende exportiert: {published.name}")

        if not show_export_result(result, output_path, failure_title="Symbol-Legende", on_success=on_success):
            return None
        return written[0]
