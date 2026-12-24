"""Facade module preserving the public MainWindow import path and constants.

Split across `main_window_*.py` mixin files (see docs/ARCHITEKTUR.md and
the file-size-split plan) to stay under the project's ~300-line-of-code
convention. Internal mixin files import their own dependencies directly
from their source modules (e.g. `main_window_types.py`,
`main_window_constants.py`), never from this facade - this facade exists
for external callers/tests only (see e.g.
tests/test_person_area_finished.py, tests/test_extra_sequence.py, which
import `MainWindow`/`CorrectionTemplate`/`DraftRegion`
directly from here).
"""

from __future__ import annotations

from app.adapters.gui.main_window_types import CorrectionTemplate, DraftRegion
from app.adapters.gui.main_window_constants import (
    CORRECTION_DEFAULT_COLOR_NAME,
    CORRECTION_DEFAULT_FONT_SIZE_PT,
    CORRECTION_MARKER_COLORS,
    SUPERSYMBOL_OPERATOR_BY_LABEL,
    SUPERSYMBOL_OPERATOR_LABELS,
    SUPERSYMBOL_SUM_SCOPE_LABEL,
)

from app.adapters.gui.main_window_base import MainWindowBase
from app.adapters.gui.main_window_layout import MainWindowLayoutMixin
from app.adapters.gui.main_window_dispatch import MainWindowDispatchMixin
from app.adapters.gui.main_window_supersymbol import MainWindowSupersymbolMixin
from app.adapters.gui.main_window_correction_markers_export import MainWindowCorrectionMarkersExportMixin
from app.adapters.gui.main_window_pdf_mark_sync import MainWindowPdfMarkSyncMixin
from app.adapters.gui.main_window_pdf_mark_background import MainWindowPdfMarkBackgroundMixin
from app.adapters.gui.main_window_correction_markers_clipboard import MainWindowCorrectionMarkersClipboardMixin
from app.adapters.gui.main_window_correction_markers_transform import MainWindowCorrectionMarkersTransformMixin
from app.adapters.gui.main_window_correction_markers import MainWindowCorrectionMarkersMixin
from app.adapters.gui.main_window_correction_marker_palette import MainWindowCorrectionMarkerPaletteMixin
from app.adapters.gui.main_window_correction_sync import MainWindowCorrectionSyncMixin
from app.adapters.gui.main_window_correction_zoom import MainWindowCorrectionZoomMixin
from app.adapters.gui.main_window_correction_completion import MainWindowCorrectionCompletionMixin
from app.adapters.gui.main_window_correction_checklist import MainWindowCorrectionChecklistMixin
from app.adapters.gui.main_window_correction_expectations import MainWindowCorrectionExpectationsMixin
from app.adapters.gui.main_window_correction_panel import MainWindowCorrectionPanelMixin
from app.adapters.gui.main_window_correction_form import MainWindowCorrectionFormMixin
from app.adapters.gui.main_window_correction_keys import MainWindowCorrectionKeysMixin
from app.adapters.gui.main_window_naming import MainWindowNamingMixin
from app.adapters.gui.main_window_scan_workshop import MainWindowScanWorkshopMixin
from app.adapters.gui.main_window_scan_workshop_auto import MainWindowScanWorkshopAutoMixin
from app.adapters.gui.main_window_scan_workshop_super import MainWindowScanWorkshopSuperMixin
from app.adapters.gui.main_window_scan_workshop_view import MainWindowScanWorkshopViewMixin
from app.adapters.gui.main_window_scan_workshop_zoom import MainWindowScanWorkshopZoomMixin
from app.adapters.gui.main_window_naming_capture import MainWindowNamingCaptureMixin
from app.adapters.gui.main_window_extra_pages import MainWindowExtraPagesMixin
from app.adapters.gui.main_window_extra_pages_popup import MainWindowExtraPagesPopupMixin
from app.adapters.gui.main_window_import_split import MainWindowImportSplitMixin
from app.adapters.gui.main_window_import_split_view import MainWindowImportSplitViewMixin
from app.adapters.gui.main_window_import_split_input import MainWindowImportSplitInputMixin
from app.adapters.gui.main_window_import_split_exam import MainWindowImportSplitExamMixin
from app.adapters.gui.main_window_import_split_export import MainWindowImportSplitExportMixin
from app.adapters.gui.main_window_import_split_groups import MainWindowImportSplitGroupsMixin
from app.adapters.gui.main_window_import_split_order import MainWindowImportSplitOrderMixin
from app.adapters.gui.main_window_grading_scale import MainWindowGradingScaleMixin
from app.adapters.gui.main_window_task_categories import MainWindowTaskCategoriesMixin
from app.adapters.gui.main_window_evaluation import MainWindowEvaluationMixin
from app.adapters.gui.main_window_evaluation_overview import MainWindowEvaluationOverviewMixin
from app.adapters.gui.main_window_evaluation_overview_actions import MainWindowEvaluationOverviewActionsMixin
from app.adapters.gui.main_window_evaluation_person import MainWindowEvaluationPersonMixin
from app.adapters.gui.main_window_evaluation_statistics import MainWindowEvaluationStatisticsMixin
from app.adapters.gui.main_window_evaluation_symbols import MainWindowEvaluationSymbolsMixin
from app.adapters.gui.main_window_evaluation_task import MainWindowEvaluationTaskMixin
from app.adapters.gui.main_window_batch_export import MainWindowBatchExportMixin
from app.adapters.gui.main_window_course_grades import MainWindowCourseGradesMixin
from app.adapters.gui.main_window_reading_canvas import MainWindowReadingCanvasMixin
from app.adapters.gui.main_window_reading import MainWindowReadingMixin
from app.adapters.gui.main_window_zuschnitt_navigation import MainWindowZuschnittNavigationMixin
from app.adapters.gui.main_window_correction_core import MainWindowCorrectionCoreMixin
from app.adapters.gui.main_window_correction_navigation import MainWindowCorrectionNavigationMixin
from app.adapters.gui.main_window_correction_segments import MainWindowCorrectionSegmentsMixin
from app.adapters.gui.main_window_correction_steps import MainWindowCorrectionStepsMixin
from app.adapters.gui.main_window_correction_results import MainWindowCorrectionResultsMixin
from app.adapters.gui.main_window_correction_results_view import MainWindowCorrectionResultsViewMixin
from app.adapters.gui.main_window_region_editor import MainWindowRegionEditorMixin
from app.adapters.gui.main_window_region_form import MainWindowRegionFormMixin
from app.adapters.gui.main_window_task_checklist import MainWindowTaskChecklistMixin
from app.adapters.gui.main_window_page_render import MainWindowPageRenderMixin
from app.adapters.gui.main_window_region_redraw import MainWindowRegionRedrawMixin
from app.adapters.gui.main_window_region_specs import MainWindowRegionSpecsMixin
from app.adapters.gui.zuschnitt_drafts import MainWindowZuschnittDraftsMixin
from app.adapters.gui.main_window_shortcuts_debug import MainWindowShortcutsDebugMixin
from app.adapters.gui.main_window_shortcuts import MainWindowShortcutsMixin
from app.adapters.gui.main_window_shortcut_table import MainWindowShortcutTableMixin
from app.adapters.gui.main_window_exam_details import MainWindowExamDetailsMixin
from app.adapters.gui.main_window_submissions import MainWindowSubmissionsMixin
from app.adapters.gui.main_window_menu import MainWindowMenuMixin
from app.adapters.gui.main_window_export_settings import MainWindowExportSettingsMixin
from app.adapters.gui.main_window_text_font import MainWindowTextFontMixin
from app.adapters.gui.main_window_overview import MainWindowOverviewMixin
from app.adapters.gui.main_window_view_state import MainWindowViewStateMixin
from app.adapters.gui.main_window_view_transitions import MainWindowViewTransitionsMixin
from app.adapters.gui.main_window_theme import MainWindowThemeMixin


class MainWindow(
    MainWindowLayoutMixin,
    MainWindowDispatchMixin,
    MainWindowSupersymbolMixin,
    MainWindowCorrectionMarkersExportMixin,
    MainWindowPdfMarkSyncMixin,
    MainWindowPdfMarkBackgroundMixin,
    MainWindowCorrectionMarkersClipboardMixin,
    MainWindowCorrectionMarkersTransformMixin,
    MainWindowCorrectionMarkersMixin,
    MainWindowCorrectionMarkerPaletteMixin,
    MainWindowCorrectionSyncMixin,
    MainWindowCorrectionZoomMixin,
    MainWindowCorrectionCompletionMixin,
    MainWindowCorrectionFormMixin,
    MainWindowCorrectionExpectationsMixin,
    MainWindowCorrectionPanelMixin,
    MainWindowCorrectionChecklistMixin,
    MainWindowCorrectionKeysMixin,
    MainWindowNamingMixin,
    MainWindowScanWorkshopMixin,
    MainWindowScanWorkshopAutoMixin,
    MainWindowScanWorkshopSuperMixin,
    MainWindowScanWorkshopViewMixin,
    MainWindowScanWorkshopZoomMixin,
    MainWindowNamingCaptureMixin,
    MainWindowExtraPagesMixin,
    MainWindowExtraPagesPopupMixin,
    MainWindowImportSplitMixin,
    MainWindowImportSplitViewMixin,
    MainWindowImportSplitInputMixin,
    MainWindowImportSplitExamMixin,
    MainWindowImportSplitExportMixin,
    MainWindowImportSplitGroupsMixin,
    MainWindowImportSplitOrderMixin,
    MainWindowGradingScaleMixin,
    MainWindowTaskCategoriesMixin,
    MainWindowEvaluationMixin,
    MainWindowEvaluationOverviewMixin,
    MainWindowEvaluationOverviewActionsMixin,
    MainWindowEvaluationPersonMixin,
    MainWindowEvaluationTaskMixin,
    MainWindowEvaluationStatisticsMixin,
    MainWindowEvaluationSymbolsMixin,
    MainWindowBatchExportMixin,
    MainWindowCourseGradesMixin,
    MainWindowReadingCanvasMixin,
    MainWindowReadingMixin,
    MainWindowZuschnittNavigationMixin,
    MainWindowCorrectionCoreMixin,
    MainWindowCorrectionNavigationMixin,
    MainWindowCorrectionSegmentsMixin,
    MainWindowCorrectionStepsMixin,
    MainWindowCorrectionResultsMixin,
    MainWindowCorrectionResultsViewMixin,
    MainWindowRegionEditorMixin,
    MainWindowRegionFormMixin,
    MainWindowTaskChecklistMixin,
    MainWindowPageRenderMixin,
    MainWindowRegionRedrawMixin,
    MainWindowRegionSpecsMixin,
    MainWindowZuschnittDraftsMixin,
    MainWindowShortcutsDebugMixin,
    MainWindowShortcutTableMixin,
    MainWindowShortcutsMixin,
    MainWindowMenuMixin,
    MainWindowTextFontMixin,
    MainWindowExportSettingsMixin,
    MainWindowExamDetailsMixin,
    MainWindowSubmissionsMixin,
    MainWindowOverviewMixin,
    MainWindowViewStateMixin,
    MainWindowViewTransitionsMixin,
    MainWindowThemeMixin,
    MainWindowBase,
):
    """Tkinter-Desktopanwendung fuer die Klausurkorrektur."""
