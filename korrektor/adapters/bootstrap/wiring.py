from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from korrektor.app_info import APP_INFO, AppInfo
from bw_gui.files import query
from bw_gui.runtime import AppShellConfig
from korrektor.adapters.undo import UndoHistory
from korrektor.core.domain.progress import ProgressCalculator
from korrektor.core.ports.catalog_source import CatalogSource
from korrektor.core.ports.repositories import MarkSampleRepository
from korrektor.core.usecases.create_exam_usecase import CreateExamUseCase
from korrektor.core.usecases.submissions_usecase import AddSubmissionsUseCase, DeleteSubmissionsUseCase
from korrektor.core.usecases.adopt_exam_usecase import AdoptExamUseCase
from korrektor.core.usecases.export_scores_usecase import ExportScoresUseCase
from korrektor.core.usecases.export_student_result_usecase import ExportStudentResultUseCase
from korrektor.core.usecases.export_symbol_legend_usecase import ExportSymbolLegendUseCase
from korrektor.core.usecases.list_exams_usecase import ListExamsUseCase
from korrektor.core.usecases.load_exam_usecase import LoadExamUseCase
from korrektor.core.usecases.save_score_usecase import SaveScoreUseCase
from korrektor.core.usecases.set_reading_complete_usecase import SetReadingCompleteUseCase
from korrektor.infrastructure.pdf.own_rewrites import OwnRewrites
from korrektor.infrastructure.repositories.csv_score_export_repository import CsvScoreExportRepository
from korrektor.infrastructure.repositories.csv_score_repository import CsvScoreRepository
from korrektor.infrastructure.repositories.exam_erasure import ExamErasure
from korrektor.infrastructure.repositories.json_app_settings_repository import AppRuntimeSettings, JsonAppSettingsRepository
from korrektor.infrastructure.repositories.json_exam_repository import JsonExamRepository
from korrektor.infrastructure.repositories.json_grading_scale_repository import JsonGradingScaleRepository
from korrektor.infrastructure.repositories.mark_sample_repository import JsonMarkSampleRepository
from korrektor.infrastructure.repositories.pdf_mark_state_repository import PdfMarkStateRepository
from korrektor.infrastructure.repositories.pymupdf_scan_repository import PyMuPdfScanRepository
from korrektor.infrastructure.repositories.retention_ledger_repository import RetentionLedgerRepository
from korrektor.infrastructure.rendering.symbol_legend_renderer import MatplotlibSymbolLegendExportRepository
from korrektor.infrastructure.rendering.matplotlib_student_result_export_repository import (
    MatplotlibStudentResultExportRepository,
)


@dataclass(frozen=True)
class GuiDependencies:
    list_exams_usecase: ListExamsUseCase
    create_exam_usecase: CreateExamUseCase
    add_submissions_usecase: AddSubmissionsUseCase
    delete_submissions_usecase: DeleteSubmissionsUseCase
    adopt_exam_usecase: AdoptExamUseCase
    load_exam_usecase: LoadExamUseCase
    save_score_usecase: SaveScoreUseCase
    export_scores_usecase: ExportScoresUseCase
    export_student_result_usecase: ExportStudentResultUseCase
    export_symbol_legend_usecase: ExportSymbolLegendUseCase
    set_reading_complete_usecase: SetReadingCompleteUseCase
    exam_repository: JsonExamRepository
    score_repository: CsvScoreRepository
    pdf_mark_state_repository: PdfMarkStateRepository
    exam_erasure: ExamErasure
    retention_ledger_repository: RetentionLedgerRepository
    grading_scale_repository: JsonGradingScaleRepository
    mark_sample_repository: MarkSampleRepository
    settings_repository: JsonAppSettingsRepository
    runtime_settings: AppRuntimeSettings
    undo_history: UndoHistory
    own_rewrites: OwnRewrites
    app_info: AppInfo
    shell_config: AppShellConfig
    exam_storage_notice: str | None = None
    # Source of grading catalogs (Blattwerk through Schulpilot's bridge); None = Korrektor on its own:
    # no linking, re-reading or editing of a `.kbw` (`core/ports/catalog_source`).
    catalog_source: CatalogSource | None = None


AppDependencies = GuiDependencies


def build_gui_dependencies(base_dir: Path, *, catalog_source: CatalogSource | None = None) -> GuiDependencies:
    """Build every dependency of the window from the program folder ``base_dir``.

    Args:
        base_dir: Korrektor's program folder (portable data, default exam index).
        catalog_source: The source of grading catalogs handed in by a host (Schulpilot);
            ``None`` when Korrektor runs on its own.
    """
    default_index_root = query.real_path(base_dir / ".korrektor_index")
    settings_repository = JsonAppSettingsRepository(
        app_name=APP_INFO.appdata_folder,
        base_dir=base_dir,
        default_exam_index_dir=default_index_root,
    )
    runtime_settings = settings_repository.load()
    undo_history = UndoHistory()

    exam_repo = JsonExamRepository(index_root=runtime_settings.exam_index_dir)
    migration_report = exam_repo.migrate_legacy_index()
    exam_storage_notice = migration_report.status_text() or exam_repo.registry.corruption_notice
    score_repo = CsvScoreRepository()
    mark_state_repo = PdfMarkStateRepository()
    export_repo = CsvScoreExportRepository()
    student_result_export_repo = MatplotlibStudentResultExportRepository()
    scan_repo = PyMuPdfScanRepository()
    grading_scale_repo = JsonGradingScaleRepository(app_name=APP_INFO.appdata_folder, base_dir=base_dir)

    progress = ProgressCalculator()

    return GuiDependencies(
        list_exams_usecase=ListExamsUseCase(exam_repo=exam_repo, progress_calculator=progress),
        create_exam_usecase=CreateExamUseCase(exam_repo=exam_repo, pdf_scan_repo=scan_repo),
        add_submissions_usecase=AddSubmissionsUseCase(exam_repo=exam_repo, pdf_scan_repo=scan_repo),
        delete_submissions_usecase=DeleteSubmissionsUseCase(exam_repo=exam_repo, score_repo=score_repo),
        adopt_exam_usecase=AdoptExamUseCase(exam_repo=exam_repo),
        load_exam_usecase=LoadExamUseCase(exam_repo=exam_repo),
        save_score_usecase=SaveScoreUseCase(score_repo=score_repo),
        export_scores_usecase=ExportScoresUseCase(export_repo=export_repo),
        export_student_result_usecase=ExportStudentResultUseCase(export_repo=student_result_export_repo),
        export_symbol_legend_usecase=ExportSymbolLegendUseCase(export_repo=MatplotlibSymbolLegendExportRepository()),
        set_reading_complete_usecase=SetReadingCompleteUseCase(exam_repo=exam_repo),
        exam_repository=exam_repo,
        score_repository=score_repo,
        pdf_mark_state_repository=mark_state_repo,
        exam_erasure=ExamErasure(exam_repo, score_repo, mark_state_repo),
        retention_ledger_repository=RetentionLedgerRepository(lambda: exam_repo.index_root),
        grading_scale_repository=grading_scale_repo,
        mark_sample_repository=JsonMarkSampleRepository(app_name=APP_INFO.appdata_folder, base_dir=base_dir),
        settings_repository=settings_repository,
        runtime_settings=runtime_settings,
        undo_history=undo_history,
        own_rewrites=OwnRewrites(),
        app_info=APP_INFO,
        shell_config=AppShellConfig(
            title=APP_INFO.window_title,
            geometry="1180x740",
            min_width=980,
            min_height=640,
        ),
        exam_storage_notice=exam_storage_notice,
        catalog_source=catalog_source,
    )
