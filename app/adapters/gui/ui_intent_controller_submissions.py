"""Abgaben nachtragen / leere Abgaben löschen: run the use cases and record one undo step each."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path

from app.adapters.gui.dialog_services import messagebox
from app.core.domain.models import ExamProject
from app.core.usecases.submissions_usecase import RosterChange


class UiIntentControllerSubmissionsMixin:
    """Change who belongs to an exam afterwards; both changes are undoable.

    History contract: a "lifecycle" step (the person list changes, so every
    person cursor is reset by `sync_current_exam_from_repository`). Undo of a
    deletion writes the deleted PDFs back byte for byte from memory and then the
    old exam payload; redo deletes them again. Adding never touches PDFs (they
    were already in the folder), so its steps only swap the exam payload.
    """

    def add_submissions_immediate(
        self, *, exam: ExamProject, display_names: Mapping[str, str] | None = None
    ) -> RosterChange | None:
        """Add all folder PDFs that are no person yet; ``None`` = nothing new or failed (reported)."""
        try:
            change = self._deps.add_submissions_usecase.execute(exam, display_names)
        except Exception as exc:
            messagebox.showerror("Abgaben nicht übernommen", str(exc))
            return None
        if change is None:
            self._app.set_status("Keine neuen Abgaben im Klausurordner")
            return None
        self._record_roster_change(change, f"{len(change.students)} Abgabe(n) übernommen")
        self._app.set_status(f"{len(change.students)} Abgabe(n) übernommen: {_names(change)}")
        return change

    def delete_submissions_immediate(self, *, exam: ExamProject, student_ids: Iterable[str]) -> RosterChange | None:
        """Delete unbewertete persons and their PDFs; ``None`` = failed (reported, nothing changed)."""
        self._app.release_exam_files()
        try:
            change = self._deps.delete_submissions_usecase.execute(exam, student_ids)
        except Exception as exc:
            messagebox.showerror("Abgaben nicht gelöscht", str(exc))
            self._app.sync_current_exam_from_repository()
            return None
        self._record_roster_change(change, f"{len(change.students)} Abgabe(n) gelöscht")
        self._app.set_status(f"{len(change.students)} Abgabe(n) gelöscht: {_names(change)}")
        return change

    def _record_roster_change(self, change: RosterChange, description: str) -> None:
        """Push the undo step of ``change`` and refresh overview and open exam."""
        repo = self._deps.exam_repository
        exam_file = repo.exam_file_for_folder(Path(change.exam.folder_path))
        pdfs = change.deleted_pdfs

        def undo() -> None:
            self._app.release_exam_files()
            repo.restore_files(pdfs)
            self._write_exam_payload(exam_file, change.before_payload)

        def redo() -> None:
            self._app.release_exam_files()
            repo.delete_files_with_snapshot(list(pdfs))
            self._write_exam_payload(exam_file, change.after_payload)

        self._record_history_action(description=description, undo=undo, redo=redo, context="lifecycle")
        self.refresh_exam_overview()
        self._app.sync_current_exam_from_repository()


def _names(change: RosterChange) -> str:
    """Comma-separated display names of the changed persons (for the status line)."""
    return ", ".join(student.display_name for student in change.students)
