from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Any, Protocol

from korrektor.core.domain.grading_scale import GradingScale, GradingScaleUsageEntry
from korrektor.core.domain.mark_samples import MarkSample
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.student_result import StudentResult
from korrektor.core.domain.symbol_usage import SymbolUsage


class ExamRepository(Protocol):
    """Exam storage port: the exam folder is the single source of all exam data (see `JsonExamRepository`)."""

    def list_exam_files(self) -> list[Path]:
        ...

    def exam_file_for_folder(self, folder: Path) -> Path:
        ...

    def exam_file_exists(self, exam_file: Path) -> bool:
        """Whether the exam data file exists, also when it is unreadable or broken (never overwrite it)."""
        ...

    def read_exam_header(self, exam_file: Path) -> dict[str, str] | None:
        ...

    def load_exam(self, exam_file: Path) -> ExamProject:
        ...

    def save_exam(self, exam: ExamProject) -> Path:
        """Write ``exam`` into its folder atomically and register it; the exam file's path.

        Pending template copies of a new catalog link (`CatalogLink.template_sources`) are
        made first. Nothing is written when saving is refused.

        Raises:
            ExamConflictError: The file changed on disk since ``exam`` was loaded.
            TemplateCopyError: A template copy failed or its PDF changed since it was read.
        """
        ...

    def delete_exam(self, exam_file: Path) -> None:
        ...

    def write_exam_payload(self, exam_file: Path, payload: dict[str, Any]) -> None:
        """Write a full exam snapshot (undo/redo or rollback) atomically."""
        ...

    def delete_files_with_snapshot(self, paths: list[Path]) -> dict[Path, bytes]:
        """Delete files (all or nothing) and return their bytes for undo."""
        ...

    def restore_files(self, snapshot: dict[Path, bytes]) -> None:
        """Write deleted files back byte for byte."""
        ...


class MarkSampleRepository(Protocol):
    """What was learned about handwritten task marks (`core/domain/mark_samples`), for all exams together."""

    def load(self) -> list[MarkSample]:
        ...

    def replace_pages(self, pages: Collection[str], samples: Sequence[MarkSample]) -> None:
        """Everything known about ``pages`` (`page_key`) is now ``samples``."""
        ...

    def save(self, samples: Sequence[MarkSample]) -> None:
        ...

    def clear(self) -> None:
        ...


class ScoreRepository(Protocol):
    def save_score(
        self,
        *,
        exam: ExamProject,
        student_id: str,
        task_code: str,
        points: float,
        max_points: float,
    ) -> None:
        ...

    def delete_score(self, *, exam: ExamProject, student_id: str, task_code: str) -> None:
        """Remove the stored points of one person and task (it is unscored again); no-op if none is stored."""
        ...

    def load_scores(self, *, exam: ExamProject) -> dict[str, dict[str, float]]:
        ...

    def load_recorded_max_points(self, *, exam: ExamProject) -> dict[str, tuple[float, int]]:
        ...


class ScoreExportRepository(Protocol):
    def export_scores(
        self,
        *,
        exam: ExamProject,
        output_csv: Path,
    ) -> None:
        ...


class PdfScanRepository(Protocol):
    def scan_exam_folder(self, folder_path: Path) -> list[tuple[str, int]]:
        ...


class GradingScaleRepository(Protocol):
    def list_scales(self) -> list[GradingScale]:
        ...

    def get_scale(self, scale_id: str) -> GradingScale | None:
        ...

    def save_scale(self, scale: GradingScale) -> GradingScale:
        ...

    def delete_scale(self, scale_id: str) -> None:
        ...

    def list_usage(self, scale_id: str | None = None) -> list[GradingScaleUsageEntry]:
        ...

    def has_usage(self, scale_id: str) -> bool:
        ...

    def record_usage(self, entry: GradingScaleUsageEntry) -> None:
        ...


class SymbolLegendExportRepository(Protocol):
    def export_symbol_legend(
        self, *, entries: Sequence[SymbolUsage], title: str, color_hex: str, output_path: Path
    ) -> None:
        ...


class StudentResultExportRepository(Protocol):
    def export_student_result(
        self, *, result: StudentResult, chart_type: str, chart_scope: str, output_path: Path
    ) -> None:
        ...
