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

from korrektor.adapters.gui.main_window_types import CorrectionTemplate, DraftRegion
from korrektor.adapters.gui.main_window_constants import (
    SUPERSYMBOL_OPERATOR_BY_LABEL,
    SUPERSYMBOL_OPERATOR_LABELS,
    SUPERSYMBOL_SUM_SCOPE_LABEL,
)

from korrektor.adapters.gui.main_window_base import MainWindowBase
from korrektor.adapters.gui.main_window_layout import MainWindowLayoutMixin
from korrektor.adapters.gui.main_window_dispatch import MainWindowDispatchMixin
from korrektor.adapters.gui.main_window_supersymbol import MainWindowSupersymbolMixin
from korrektor.adapters.gui.main_window_correction_markers_export import MainWindowCorrectionMarkersExportMixin
from korrektor.adapters.gui.main_window_pdf_mark_sync import MainWindowPdfMarkSyncMixin
from korrektor.adapters.gui.main_window_pdf_mark_background import MainWindowPdfMarkBackgroundMixin
from korrektor.adapters.gui.main_window_correction_markers_clipboard import MainWindowCorrectionMarkersClipboardMixin
from korrektor.adapters.gui.main_window_correction_markers_transform import MainWindowCorrectionMarkersTransformMixin
from korrektor.adapters.gui.main_window_correction_context_menu import MainWindowCorrectionContextMenuMixin
from korrektor.adapters.gui.main_window_correction_gestures import MainWindowCorrectionGesturesMixin
from korrektor.adapters.gui.main_window_correction_ink import MainWindowCorrectionInkMixin
from korrektor.adapters.gui.main_window_correction_mark_grips import MainWindowCorrectionMarkGripsMixin
from korrektor.adapters.gui.main_window_correction_selection import MainWindowCorrectionSelectionMixin
from korrektor.adapters.gui.main_window_correction_mark_view import MainWindowCorrectionMarkViewMixin
from korrektor.adapters.gui.main_window_correction_text_edit import MainWindowCorrectionTextEditMixin
from korrektor.adapters.gui.main_window_correction_look import MainWindowCorrectionLookMixin
from korrektor.adapters.gui.main_window_correction_markers import MainWindowCorrectionMarkersMixin
from korrektor.adapters.gui.main_window_correction_go_on import MainWindowCorrectionGoOnMixin
from korrektor.adapters.gui.main_window_correction_history import MainWindowCorrectionHistoryMixin
from korrektor.adapters.gui.main_window_correction_tool_bar import MainWindowCorrectionToolBarMixin
from korrektor.adapters.gui.main_window_correction_toolbox import MainWindowCorrectionToolboxMixin
from korrektor.adapters.gui.main_window_correction_sync import MainWindowCorrectionSyncMixin
from korrektor.adapters.gui.main_window_correction_zoom import MainWindowCorrectionZoomMixin
from korrektor.adapters.gui.main_window_correction_completion import MainWindowCorrectionCompletionMixin
from korrektor.adapters.gui.main_window_correction_checklist import MainWindowCorrectionChecklistMixin
from korrektor.adapters.gui.main_window_correction_expectations import MainWindowCorrectionExpectationsMixin
from korrektor.adapters.gui.main_window_correction_panel import MainWindowCorrectionPanelMixin
from korrektor.adapters.gui.main_window_correction_solution import MainWindowCorrectionSolutionMixin
from korrektor.adapters.gui.main_window_checkbox_reading import MainWindowCheckboxReadingMixin
from korrektor.adapters.gui.main_window_correction_form import MainWindowCorrectionFormMixin
from korrektor.adapters.gui.main_window_correction_keys import MainWindowCorrectionKeysMixin
from korrektor.adapters.gui.main_window_naming import MainWindowNamingMixin
from korrektor.adapters.gui.main_window_scan_workshop import MainWindowScanWorkshopMixin
from korrektor.adapters.gui.main_window_scan_workshop_auto import MainWindowScanWorkshopAutoMixin
from korrektor.adapters.gui.main_window_scan_workshop_hand_over import MainWindowScanWorkshopHandOverMixin
from korrektor.adapters.gui.main_window_scan_workshop_list import MainWindowScanWorkshopListMixin
from korrektor.adapters.gui.main_window_scan_workshop_page_counts import MainWindowScanWorkshopPageCountsMixin
from korrektor.adapters.gui.main_window_scan_workshop_restore import MainWindowScanWorkshopRestoreMixin
from korrektor.adapters.gui.main_window_scan_workshop_super import MainWindowScanWorkshopSuperMixin
from korrektor.adapters.gui.main_window_scan_workshop_undo import MainWindowScanWorkshopUndoMixin
from korrektor.adapters.gui.main_window_scan_workshop_view import MainWindowScanWorkshopViewMixin
from korrektor.adapters.gui.main_window_scan_workshop_zoom import MainWindowScanWorkshopZoomMixin
from korrektor.adapters.gui.main_window_naming_capture import MainWindowNamingCaptureMixin
from korrektor.adapters.gui.main_window_extra_pages import MainWindowExtraPagesMixin
from korrektor.adapters.gui.main_window_extra_pages_popup import MainWindowExtraPagesPopupMixin
from korrektor.adapters.gui.main_window_import_split import MainWindowImportSplitMixin
from korrektor.adapters.gui.main_window_import_split_view import MainWindowImportSplitViewMixin
from korrektor.adapters.gui.main_window_import_split_input import MainWindowImportSplitInputMixin
from korrektor.adapters.gui.main_window_import_split_exam import MainWindowImportSplitExamMixin
from korrektor.adapters.gui.main_window_import_split_export import MainWindowImportSplitExportMixin
from korrektor.adapters.gui.main_window_import_split_groups import MainWindowImportSplitGroupsMixin
from korrektor.adapters.gui.main_window_import_split_order import MainWindowImportSplitOrderMixin
from korrektor.adapters.gui.main_window_grading_scale import MainWindowGradingScaleMixin
from korrektor.adapters.gui.main_window_task_categories import MainWindowTaskCategoriesMixin
from korrektor.adapters.gui.main_window_evaluation import MainWindowEvaluationMixin
from korrektor.adapters.gui.main_window_evaluation_overview import MainWindowEvaluationOverviewMixin
from korrektor.adapters.gui.main_window_evaluation_overview_actions import MainWindowEvaluationOverviewActionsMixin
from korrektor.adapters.gui.main_window_evaluation_person import MainWindowEvaluationPersonMixin
from korrektor.adapters.gui.main_window_evaluation_statistics import MainWindowEvaluationStatisticsMixin
from korrektor.adapters.gui.main_window_evaluation_symbols import MainWindowEvaluationSymbolsMixin
from korrektor.adapters.gui.main_window_evaluation_task import MainWindowEvaluationTaskMixin
from korrektor.adapters.gui.main_window_batch_export import MainWindowBatchExportMixin
from korrektor.adapters.gui.main_window_course_grades import MainWindowCourseGradesMixin
from korrektor.adapters.gui.main_window_reading_canvas import MainWindowReadingCanvasMixin
from korrektor.adapters.gui.main_window_reading import MainWindowReadingMixin
from korrektor.adapters.gui.main_window_reading_zoom import MainWindowReadingZoomMixin
from korrektor.adapters.gui.main_window_zoom_controls import MainWindowZoomControlsMixin
from korrektor.adapters.gui.main_window_zuschnitt_navigation import MainWindowZuschnittNavigationMixin
from korrektor.adapters.gui.main_window_correction_core import MainWindowCorrectionCoreMixin
from korrektor.adapters.gui.main_window_correction_escape import MainWindowCorrectionEscapeMixin
from korrektor.adapters.gui.main_window_correction_navigation import MainWindowCorrectionNavigationMixin
from korrektor.adapters.gui.main_window_correction_origin import MainWindowCorrectionOriginMixin
from korrektor.adapters.gui.main_window_correction_places import MainWindowCorrectionPlacesMixin
from korrektor.adapters.gui.main_window_correction_segments import MainWindowCorrectionSegmentsMixin
from korrektor.adapters.gui.main_window_correction_steps import MainWindowCorrectionStepsMixin
from korrektor.adapters.gui.main_window_correction_results import MainWindowCorrectionResultsMixin
from korrektor.adapters.gui.main_window_correction_results_view import MainWindowCorrectionResultsViewMixin
from korrektor.adapters.gui.main_window_region_editor import MainWindowRegionEditorMixin
from korrektor.adapters.gui.main_window_region_form import MainWindowRegionFormMixin
from korrektor.adapters.gui.main_window_task_checklist import MainWindowTaskChecklistMixin
from korrektor.adapters.gui.main_window_page_render import MainWindowPageRenderMixin
from korrektor.adapters.gui.main_window_region_gestures import MainWindowRegionGesturesMixin
from korrektor.adapters.gui.main_window_region_redraw import MainWindowRegionRedrawMixin
from korrektor.adapters.gui.main_window_region_specs import MainWindowRegionSpecsMixin
from korrektor.adapters.gui.zuschnitt_drafts import MainWindowZuschnittDraftsMixin
from korrektor.adapters.gui.zuschnitt_suggestions import MainWindowZuschnittSuggestionsMixin
from korrektor.adapters.gui.main_window_auto_zuschnitt import MainWindowAutoZuschnittMixin
from korrektor.adapters.gui.main_window_template_regions import MainWindowTemplateRegionsMixin
from korrektor.adapters.gui.main_window_mark_learning import MainWindowMarkLearningMixin
from korrektor.adapters.gui.main_window_shortcuts_debug import MainWindowShortcutsDebugMixin
from korrektor.adapters.gui.main_window_shortcuts import MainWindowShortcutsMixin
from korrektor.adapters.gui.main_window_shortcut_table import MainWindowShortcutTableMixin
from korrektor.adapters.gui.main_window_exam_details import MainWindowExamDetailsMixin
from korrektor.adapters.gui.main_window_retention import MainWindowRetentionMixin
from korrektor.adapters.gui.main_window_submissions import MainWindowSubmissionsMixin
from korrektor.adapters.gui.main_window_menu import MainWindowMenuMixin
from korrektor.adapters.gui.main_window_export_settings import MainWindowExportSettingsMixin
from korrektor.adapters.gui.main_window_point_step import MainWindowPointStepMixin
from korrektor.adapters.gui.main_window_appearance import MainWindowAppearanceMixin
from korrektor.adapters.gui.main_window_overview import MainWindowOverviewMixin
from korrektor.adapters.gui.main_window_view_state import MainWindowViewStateMixin
from korrektor.adapters.gui.main_window_view_transitions import MainWindowViewTransitionsMixin
from korrektor.adapters.gui.main_window_theme import MainWindowThemeMixin


class MainWindow(
    MainWindowLayoutMixin,
    MainWindowDispatchMixin,
    MainWindowSupersymbolMixin,
    MainWindowCorrectionMarkersExportMixin,
    MainWindowPdfMarkSyncMixin,
    MainWindowPdfMarkBackgroundMixin,
    MainWindowCorrectionMarkersClipboardMixin,
    MainWindowCorrectionMarkersTransformMixin,
    MainWindowCorrectionContextMenuMixin,
    MainWindowCorrectionGesturesMixin,
    MainWindowCorrectionMarkGripsMixin,
    MainWindowCorrectionInkMixin,
    MainWindowCorrectionSelectionMixin,
    MainWindowCorrectionMarkViewMixin,
    MainWindowCorrectionTextEditMixin,
    MainWindowCorrectionMarkersMixin,
    MainWindowCorrectionLookMixin,
    MainWindowCorrectionGoOnMixin,
    MainWindowCorrectionHistoryMixin,
    MainWindowCorrectionToolBarMixin,
    MainWindowCorrectionToolboxMixin,
    MainWindowCorrectionSyncMixin,
    MainWindowCorrectionZoomMixin,
    MainWindowCorrectionCompletionMixin,
    MainWindowCorrectionFormMixin,
    MainWindowCorrectionExpectationsMixin,
    MainWindowCorrectionPanelMixin,
    MainWindowCorrectionSolutionMixin,
    MainWindowCheckboxReadingMixin,
    MainWindowCorrectionChecklistMixin,
    MainWindowCorrectionKeysMixin,
    MainWindowNamingMixin,
    MainWindowScanWorkshopMixin,
    MainWindowScanWorkshopAutoMixin,
    MainWindowScanWorkshopHandOverMixin,
    MainWindowScanWorkshopListMixin,
    MainWindowScanWorkshopPageCountsMixin,
    MainWindowScanWorkshopRestoreMixin,
    MainWindowScanWorkshopSuperMixin,
    MainWindowScanWorkshopUndoMixin,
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
    MainWindowReadingZoomMixin,
    MainWindowZoomControlsMixin,
    MainWindowZuschnittNavigationMixin,
    MainWindowCorrectionCoreMixin,
    MainWindowCorrectionEscapeMixin,
    MainWindowCorrectionNavigationMixin,
    MainWindowCorrectionOriginMixin,
    MainWindowCorrectionPlacesMixin,
    MainWindowCorrectionSegmentsMixin,
    MainWindowCorrectionStepsMixin,
    MainWindowCorrectionResultsMixin,
    MainWindowCorrectionResultsViewMixin,
    MainWindowRegionEditorMixin,
    MainWindowRegionFormMixin,
    MainWindowTaskChecklistMixin,
    MainWindowPageRenderMixin,
    MainWindowRegionGesturesMixin,
    MainWindowRegionRedrawMixin,
    MainWindowRegionSpecsMixin,
    MainWindowZuschnittDraftsMixin,
    MainWindowZuschnittSuggestionsMixin,
    MainWindowAutoZuschnittMixin,
    MainWindowTemplateRegionsMixin,
    MainWindowMarkLearningMixin,
    MainWindowShortcutsDebugMixin,
    MainWindowShortcutTableMixin,
    MainWindowShortcutsMixin,
    MainWindowMenuMixin,
    MainWindowAppearanceMixin,
    MainWindowExportSettingsMixin,
    MainWindowPointStepMixin,
    MainWindowExamDetailsMixin,
    MainWindowSubmissionsMixin,
    MainWindowRetentionMixin,
    MainWindowOverviewMixin,
    MainWindowViewStateMixin,
    MainWindowViewTransitionsMixin,
    MainWindowThemeMixin,
    MainWindowBase,
):
    """Tkinter-Desktopanwendung fuer die Klausurkorrektur."""
