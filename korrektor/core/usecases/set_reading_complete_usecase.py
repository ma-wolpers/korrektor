from __future__ import annotations

from dataclasses import replace

from korrektor.core.domain.models import ExamProject
from korrektor.core.ports.repositories import ExamRepository


class SetReadingCompleteUseCase:
    def __init__(self, exam_repo: ExamRepository) -> None:
        self._exam_repo = exam_repo

    def execute(self, *, exam: ExamProject, is_complete: bool) -> ExamProject:
        """Save ``exam`` with the new state and return the saved copy; a failed save leaves ``exam`` untouched."""
        updated = replace(exam, is_reading_complete=is_complete)
        self._exam_repo.save_exam(updated)
        return updated
