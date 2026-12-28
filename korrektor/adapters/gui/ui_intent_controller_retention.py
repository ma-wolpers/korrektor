from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from datetime import date
from pathlib import Path

from stammbuch.retention import Deferral, RetentionPolicy
from stammbuch.retention_ledger import RetentionRun

from korrektor.adapters.gui.view_models import ExamOverviewRow
from korrektor.app_info import APP_INFO
from korrektor.core.domain.exam_retention import ExamRetention, exam_retentions, retention_key
from korrektor.core.usecases.list_exams_usecase import ExamOverview
from korrektor.infrastructure.repositories.exam_remainder import StagedExam


class UiIntentControllerRetentionMixin:
    """Löschfristen: which exams are due, putting off, deleting for good.

    Deleting is no undo step, and it empties the whole undo history: its steps
    hold complete former states with names, comments and points.
    """

    def exam_retentions(
        self, exams: Collection[ExamOverviewRow | ExamOverview], policy: RetentionPolicy, today: date
    ) -> list[ExamRetention]:
        """The deletion periods of the listed exams.

        Raises:
            ValueError: An exam names no valid day of creation.
            FileServiceError: The postponements cannot be read.
        """
        deferrals = self._deps.retention_ledger_repository.load().deferrals
        return exam_retentions([(exam.exam_id, exam.exam_name, exam.origin) for exam in exams], policy, today, deferrals)

    def postpone_deletion(self, deferrals: Mapping[str, Deferral]) -> None:
        """Store postponements by key."""
        ledger = self._deps.retention_ledger_repository
        ledger.save(ledger.load().with_deferrals(deferrals))

    def erase_exam(self, exam_id: str, exam_file: Path) -> list[str]:
        """Delete everything Korrektor keeps in the exam folder, PDFs and backups included.

        Returns:
            Names of the files left in the folder, which Korrektor does not know.
        """
        return self._delete_for_good(exam_id, lambda: self._deps.exam_erasure.erase(exam_file))

    def replace_by_anonymized(self, staged: StagedExam) -> list[str]:
        """Put the checked exam without persons in place of the original; result as for `erase_exam`."""
        return self._delete_for_good(staged.source.exam_id, lambda: self._deps.exam_erasure.confirm(staged))

    def finish_interrupted_deletions(self) -> int:
        """Finish decided deletions; returns how many there were.

        Raises:
            FileServiceError: One could not be finished; it is tried again next time.
        """
        finished = self._deps.exam_erasure.resume()
        if finished:
            self._log_deletion(finished)
        return len(finished)

    def _delete_for_good(self, exam_id: str, run: Callable[[], list[str]]) -> list[str]:
        """Run a deletion, forget the undo steps and note it in the log."""
        try:
            left = run()
        finally:  # an interrupted deletion is finished later: no step may bring back a part of it
            self._deps.undo_history.discard(lambda _step: True)
        self._log_deletion([exam_id])
        return left

    def _log_deletion(self, exam_ids: Collection[str]) -> None:
        """Count the deletion in the log and forget the postponements with their reasons."""
        ledger = self._deps.retention_ledger_repository
        run = RetentionRun(date.today(), APP_INFO.name, len(exam_ids))
        ledger.save(ledger.load().with_run(run, [retention_key(exam_id) for exam_id in exam_ids]))
