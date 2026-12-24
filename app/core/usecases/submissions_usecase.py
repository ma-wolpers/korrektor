"""Add submissions to an existing exam afterwards, or delete unbewertete ones (with their PDFs).

Both use cases return a `RosterChange` that carries everything undo/redo needs:
the exam payload before and after, and - for deletions - the exact bytes of
each deleted PDF (kept in memory for the session history only).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bw_gui.files import atomic_write_bytes, delete_file, read_bytes

from app.core.domain.models import ExamProject, StudentExam
from app.core.domain.submission_roster import add_submissions, evaluation_traces, plan_new_submissions, remove_submissions
from app.core.ports.repositories import ExamRepository, PdfScanRepository, ScoreRepository


@dataclass(slots=True)
class RosterChange:
    """One saved change of the person list.

    Attributes:
        exam: The saved exam (reloaded state).
        students: Persons added or removed.
        before_payload / after_payload: Exam snapshots for undo/redo.
        deleted_pdfs: ``{path: bytes}`` of deleted PDFs (empty when adding).
    """

    exam: ExamProject
    students: list[StudentExam]
    before_payload: dict[str, Any]
    after_payload: dict[str, Any]
    deleted_pdfs: dict[Path, bytes] = field(default_factory=dict)


class SubmissionConflictError(ValueError):
    """Some PDFs cannot be added (duplicate id); nothing was changed."""


class SubmissionEvaluatedError(ValueError):
    """A submission chosen for deletion is (meanwhile) evaluated; nothing was changed."""


class AddSubmissionsUseCase:
    """"Neue Abgaben übernehmen": folder PDFs that are no person yet become persons."""

    def __init__(self, exam_repo: ExamRepository, pdf_scan_repo: PdfScanRepository) -> None:
        self._exam_repo = exam_repo
        self._pdf_scan_repo = pdf_scan_repo

    def pending(self, exam: ExamProject, display_names: Mapping[str, str] | None = None):
        """Plan only (for the confirmation question): see `plan_new_submissions`."""
        return plan_new_submissions(exam, self._pdf_scan_repo.scan_exam_folder(Path(exam.folder_path)), display_names)

    def execute(self, exam: ExamProject, display_names: Mapping[str, str] | None = None) -> RosterChange | None:
        """Add all new folder PDFs and save; ``None`` when there is nothing new.

        Raises:
            SubmissionConflictError: A new file collides with an existing id -
                then nothing is added (all or nothing).
        """
        plan = self.pending(exam, display_names)
        if plan.conflicts:
            raise SubmissionConflictError("\n".join(plan.conflicts))
        if not plan.new_students:
            return None
        before = exam.to_dict()
        add_submissions(exam, plan.new_students)
        exam_file = self._exam_repo.save_exam(exam)
        saved = self._exam_repo.load_exam(exam_file)
        return RosterChange(saved, plan.new_students, before, saved.to_dict())


class DeleteSubmissionsUseCase:
    """"Leere Abgaben löschen": only unbewertete persons; their PDF files are deleted for good."""

    def __init__(self, exam_repo: ExamRepository, score_repo: ScoreRepository) -> None:
        self._exam_repo = exam_repo
        self._score_repo = score_repo

    def traces(self, exam: ExamProject) -> dict[str, list[str]]:
        """``{student_id: reasons}`` for every person (empty list = deletable)."""
        scores = self._score_repo.load_scores(exam=exam)
        return {student.student_id: evaluation_traces(exam, scores, student.student_id) for student in exam.students}

    def execute(self, exam: ExamProject, student_ids: Iterable[str]) -> RosterChange:
        """Delete the chosen persons and their PDFs, then save; roll back on any failure.

        Order: check again (scores may have changed since the dialog) -> read
        all PDF bytes -> save the exam -> delete the files. If a file cannot be
        deleted, already deleted files are written back and the old exam
        payload is restored before the error is re-raised.

        Raises:
            SubmissionEvaluatedError: A chosen person is evaluated.
        """
        ids = list(dict.fromkeys(student_ids))
        traces = self.traces(exam)
        evaluated = [f"{sid}: {', '.join(traces[sid])}" for sid in ids if traces.get(sid)]
        if evaluated:
            raise SubmissionEvaluatedError("Bereits bewertet:\n" + "\n".join(evaluated))
        folder = Path(exam.folder_path)
        exam_file = self._exam_repo.exam_file_for_folder(folder)
        before = exam.to_dict()
        removed = remove_submissions(exam, ids)
        pdfs = {folder / s.pdf_filename: read_bytes(folder / s.pdf_filename) for s in removed if (folder / s.pdf_filename).exists()}
        self._exam_repo.save_exam(exam)
        deleted: dict[Path, bytes] = {}
        try:
            for path, content in pdfs.items():
                delete_file(path)
                deleted[path] = content
        except Exception:
            restore_pdfs(deleted)
            self._exam_repo.write_exam_payload(exam_file, before)
            raise
        saved = self._exam_repo.load_exam(exam_file)
        return RosterChange(saved, removed, before, saved.to_dict(), pdfs)


def restore_pdfs(pdfs: Mapping[Path, bytes]) -> None:
    """Write deleted PDFs back byte for byte (undo of a deletion)."""
    for path, content in pdfs.items():
        atomic_write_bytes(path, content)


def delete_pdfs(pdfs: Iterable[Path]) -> None:
    """Delete PDFs again (redo of a deletion); missing files are fine."""
    for path in pdfs:
        delete_file(path, missing_ok=True)
