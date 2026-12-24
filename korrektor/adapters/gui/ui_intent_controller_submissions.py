"""Abgaben nachtragen (folder, Sammel-PDF with Nachscans) / leere Abgaben löschen: one undo step each."""

from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path

import fitz
from bw_gui.files import FileAlreadyExistsError

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.ui_intent_controller_pdf_replacement import replacement_temp_path
from korrektor.core.domain.exam_import_plan import ExamImportPlan, apply_exam_import
from korrektor.core.domain.models import ExamProject
from korrektor.core.usecases.submissions_usecase import RosterChange
from korrektor.infrastructure.pdf.pdf_replacement import ScanWorkshopApplyError
from korrektor.infrastructure.pdf.pdf_splitter import SplitWriteError, append_ranges, remove_files, write_split_outputs


class UiIntentControllerSubmissionsMixin:
    """Change who belongs to an exam afterwards; both changes are undoable.

    History contract: a "lifecycle" step (the person list changes, so every
    person cursor is reset by `sync_current_exam_from_repository`). Undo of a
    deletion writes the deleted PDFs back byte for byte from memory and then the
    old exam payload; redo deletes them again. Adding never touches PDFs (they
    were already in the folder), so its steps only swap the exam payload.
    """

    def add_submissions_immediate(
        self, *, exam: ExamProject
    ) -> RosterChange | None:
        """Add all folder PDFs that are no person yet; ``None`` = nothing new or failed (reported)."""
        try:
            change = self._deps.add_submissions_usecase.execute(exam)
        except Exception as exc:
            messagebox.showerror("Abgaben nicht übernommen", str(exc))
            return None
        if change is None:
            self._app.set_status("Keine neuen Abgaben im Klausurordner")
            return None
        self._record_roster_change(change, f"{len(change.students)} Abgabe(n) übernommen")
        self._app.set_status(f"{len(change.students)} Abgabe(n) übernommen: {_names(change)}")
        return change

    def import_split_into_exam_immediate(self, *, exam: ExamProject, document: fitz.Document, plan: ExamImportPlan) -> ExamProject:
        """Write a split Sammel-PDF into ``exam``: new submissions as new files, Nachscans at the end of existing PDFs.

        Order: new files (never overwriting) -> new versions of the extended
        PDFs as temp files -> `_swap_pdfs_and_save` (originals kept, exam
        saved, one undo step). All or nothing: on any failure the new files
        and temp files are removed again and PDFs and exam are as before.
        Undo puts the old PDFs and the person list back; the files of new
        submissions stay in the folder, as after "Neue Abgaben übernehmen".

        Args:
            exam: The freshly loaded exam (not changed itself).
            document: The open Sammel-PDF; only read.
            plan: From `plan_exam_import`, without problems.

        Returns:
            The saved exam.

        Raises:
            FileAlreadyExistsError: A new submission's file already exists; nothing was written.
            SplitWriteError: Writing, swapping or saving failed (rolled back).
        """
        folder = Path(exam.folder_path)
        written: list[Path] = []
        temp_by_target: dict[Path, Path] = {}
        try:
            written = write_split_outputs(document, plan.new_files, folder)
            page_counts = {}
            for append in plan.appends:
                target = folder / append.student.pdf_filename
                temp_by_target[target] = replacement_temp_path(target)
                page_counts[target.name] = append_ranges(document, append.page_ranges, target, temp_by_target[target])
            changed = ExamProject.from_dict(exam.to_dict())
            apply_exam_import(changed, plan, page_counts)
            updated, _backup = self._swap_pdfs_and_save(
                before_payload=exam.to_dict(), exam=changed, temp_by_target=temp_by_target,
                description=_import_summary(plan), context="lifecycle",
            )
        except (FileAlreadyExistsError, SplitWriteError):
            raise  # nothing written, or already rolled back by `write_split_outputs`
        except Exception as exc:
            leftovers = remove_files([*written, *temp_by_target.values()])
            if isinstance(exc, ScanWorkshopApplyError):
                self._app.sync_current_exam_from_repository()  # its windows were released before the swap
                raise SplitWriteError(exc.cause, [*exc.leftover_files, *leftovers]) from exc
            raise SplitWriteError(exc, leftovers) from exc
        self._app.set_status(_import_summary(plan))
        return updated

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


def _import_summary(plan: ExamImportPlan) -> str:
    """``"Nachscans an 2 Abgabe(n) angehängt, 1 neue Abgabe(n)"`` - undo text and status line of a split into an exam."""
    parts = [f"Nachscans an {len(plan.appends)} Abgabe(n) angehängt"] if plan.appends else []
    parts += [f"{len(plan.new_files)} neue Abgabe(n)"] if plan.new_files else []
    return ", ".join(parts)


def _names(change: RosterChange) -> str:
    """Comma-separated display names of the changed persons (for the status line)."""
    return ", ".join(student.display_name for student in change.students)
