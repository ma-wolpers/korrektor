"""Facade module preserving the public UiIntentController import path.

Split across `ui_intent_controller_*.py` mixin files (see docs/ARCHITEKTUR.md
and the file-size-split plan) to stay under the project's ~300-line-of-code
convention. Internal mixin files import their own dependencies directly from
their source modules (e.g. `korrektor.adapters.gui.dialog_services`), never from
this facade - this facade exists for external callers/tests only.
"""

from __future__ import annotations

from korrektor.adapters.gui.dialog_services import filedialog, messagebox, simpledialog  # noqa: F401 - re-exported: tests patch uic_module.messagebox

from korrektor.adapters.gui.ui_intent_controller_annotations import UiIntentControllerAnnotationsMixin
from korrektor.adapters.gui.ui_intent_controller_base import UiIntentControllerBase
from korrektor.adapters.gui.ui_intent_controller_batch_export import UiIntentControllerBatchExportMixin
from korrektor.adapters.gui.ui_intent_controller_blattwerk import UiIntentControllerBlattwerkMixin
from korrektor.adapters.gui.ui_intent_controller_checklist import UiIntentControllerChecklistMixin
from korrektor.adapters.gui.ui_intent_controller_completion import UiIntentControllerCompletionMixin
from korrektor.adapters.gui.ui_intent_controller_course_grades import UiIntentControllerCourseGradesMixin
from korrektor.adapters.gui.ui_intent_controller_exam_details import UiIntentControllerExamDetailsMixin
from korrektor.adapters.gui.ui_intent_controller_submissions import UiIntentControllerSubmissionsMixin
from korrektor.adapters.gui.ui_intent_controller_exam_evaluation import UiIntentControllerExamEvaluationMixin
from korrektor.adapters.gui.ui_intent_controller_exam_storage import UiIntentControllerExamStorageMixin
from korrektor.adapters.gui.ui_intent_controller_expectation_edit import UiIntentControllerExpectationEditMixin
from korrektor.adapters.gui.ui_intent_controller_grading_scale import UiIntentControllerGradingScaleMixin
from korrektor.adapters.gui.ui_intent_controller_grading_scale_transfer import UiIntentControllerGradingScaleTransferMixin
from korrektor.adapters.gui.ui_intent_controller_history import UiIntentControllerHistoryMixin
from korrektor.adapters.gui.ui_intent_controller_naming import UiIntentControllerNamingMixin
from korrektor.adapters.gui.ui_intent_controller_overview import UiIntentControllerOverviewMixin
from korrektor.adapters.gui.ui_intent_controller_page_coverage import UiIntentControllerPageCoverageMixin
from korrektor.adapters.gui.ui_intent_controller_pdf_replacement import UiIntentControllerPdfReplacementMixin
from korrektor.adapters.gui.ui_intent_controller_restore import UiIntentControllerRestoreMixin
from korrektor.adapters.gui.ui_intent_controller_retention import UiIntentControllerRetentionMixin
from korrektor.adapters.gui.ui_intent_controller_scan_workshop import UiIntentControllerScanWorkshopMixin
from korrektor.adapters.gui.ui_intent_controller_regions import UiIntentControllerRegionsMixin
from korrektor.adapters.gui.ui_intent_controller_scoring import UiIntentControllerScoringMixin
from korrektor.adapters.gui.ui_intent_controller_superposition import UiIntentControllerSuperpositionMixin
from korrektor.adapters.gui.ui_intent_controller_checkboxes import UiIntentControllerCheckboxesMixin
from korrektor.adapters.gui.ui_intent_controller_supersymbol import UiIntentControllerSupersymbolMixin
from korrektor.adapters.gui.ui_intent_controller_student_result import UiIntentControllerStudentResultMixin
from korrektor.adapters.gui.ui_intent_controller_student_result_pdf_export import UiIntentControllerStudentResultPdfExportMixin
from korrektor.adapters.gui.ui_intent_controller_task_categories import UiIntentControllerTaskCategoriesMixin


class UiIntentController(
    UiIntentControllerAnnotationsMixin,
    UiIntentControllerBatchExportMixin,
    UiIntentControllerBlattwerkMixin,
    UiIntentControllerChecklistMixin,
    UiIntentControllerCheckboxesMixin,
    UiIntentControllerExpectationEditMixin,
    UiIntentControllerGradingScaleMixin,
    UiIntentControllerGradingScaleTransferMixin,
    UiIntentControllerSuperpositionMixin,
    UiIntentControllerExamEvaluationMixin,
    UiIntentControllerStudentResultMixin,
    UiIntentControllerCourseGradesMixin,
    UiIntentControllerStudentResultPdfExportMixin,
    UiIntentControllerSupersymbolMixin,
    UiIntentControllerTaskCategoriesMixin,
    UiIntentControllerNamingMixin,
    UiIntentControllerRetentionMixin,
    UiIntentControllerCompletionMixin,
    UiIntentControllerRegionsMixin,
    UiIntentControllerPageCoverageMixin,
    UiIntentControllerScanWorkshopMixin,
    UiIntentControllerRestoreMixin,
    UiIntentControllerPdfReplacementMixin,
    UiIntentControllerScoringMixin,
    UiIntentControllerOverviewMixin,
    UiIntentControllerExamStorageMixin,
    UiIntentControllerExamDetailsMixin,
    UiIntentControllerSubmissionsMixin,
    UiIntentControllerHistoryMixin,
    UiIntentControllerBase,
):
    """GUI-facing orchestration layer wrapping use-cases/repositories."""
