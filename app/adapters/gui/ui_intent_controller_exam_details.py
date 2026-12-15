"""'Klausurdaten bearbeiten': name, Klasse, Fach, Blattwerk-Klausur and the exam folder stay changeable - every change undoable."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from app.adapters.gui import blattwerk_texts
from app.adapters.gui.dialog_services import messagebox
from app.core.domain.blattwerk_catalog import BlattwerkLink
from app.core.domain.exam_details import ExamDetails
from app.core.domain.models import ExamProject


class UiIntentControllerExamDetailsMixin:
    """Edit the descriptive data of an exam and rename its folder (user rule: entered data is always changeable).

    History contract:

    - Only name/Klasse/Fach changed: a "content" step with exam payload
      snapshots (`_record_exam_payload_action`); the open view stays as it is.
    - Folder renamed: a "lifecycle" step that replays the rename and writes
      the full exam payload at the destination (`_replay_exam_folder_move`).
      Undo is strictly LIFO, so older history entries that still name the
      old folder only run again after this step was undone - when the
      folder is back at its old place.
    """

    def edit_exam_details_immediate(
        self, *, exam: ExamProject, details: ExamDetails, folder_name: str, blattwerk: BlattwerkLink | None = None
    ) -> ExamProject | None:
        """Save new details and, if ``folder_name`` differs, rename the exam folder; ``None`` = failed or unchanged.

        ``folder_name`` must already be a valid folder name (the form checks it
        with `folder_name_problem`); an existing other folder of that name is
        refused here again (`move_exam_folder`).

        Blattwerk-Klausur: if ``details.blattwerk_source`` differs from the
        linked one, ``blattwerk`` is the newly read link (``None`` = removed);
        the changes are shown and decided in `_exam_with_blattwerk` (cancel =
        nothing is saved) and saved in the same undo step as the other details.
        """
        details = details.stripped()
        old_folder = Path(exam.folder_path)
        new_folder = old_folder.with_name(folder_name.strip())
        moves = new_folder.name != old_folder.name
        if details == ExamDetails.of(exam) and not moves:
            self._app.set_status("Klausurdaten unverändert")
            return None
        before_payload = exam.to_dict()
        changed = replace(exam, exam_name=details.name, school_class=details.school_class, subject=details.subject)
        if details.blattwerk_source != ExamDetails.of(exam).blattwerk_source:
            changed = self._exam_with_blattwerk(changed, blattwerk, title=blattwerk_texts.LINK_TITLE)
            if changed is None:
                return None
        if moves:
            return self._move_exam_folder_with_details(changed, old_folder, new_folder, before_payload)
        exam_file = self._save_exam_guarded(changed)
        if exam_file is None:
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        self._record_exam_payload_action(
            description=f"Klausurdaten geändert: {updated.exam_name}",
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=updated.to_dict(),
        )
        self.refresh_exam_overview()
        self._app.set_status(f"Klausurdaten gespeichert: {updated.exam_name}")
        return updated

    def _move_exam_folder_with_details(
        self, changed: ExamProject, old_folder: Path, new_folder: Path, before_payload: dict[str, object]
    ) -> ExamProject | None:
        """Rename the folder, save ``changed`` there and record one lifecycle step; roll back on a failed save."""
        repo = self._deps.exam_repository
        self._app.release_exam_files()
        try:
            new_file = repo.move_exam_folder(old_folder, new_folder)
        except OSError as exc:
            messagebox.showerror(
                "Ordner nicht umbenannt",
                f"{exc}\n\nIst eine Datei aus dem Klausurordner noch in einem anderen Programm geöffnet "
                "(z. B. im Explorer oder PDF-Programm)? Es wurde nichts geändert.",
            )
            return None
        changed.folder_path = str(new_file.parent)
        try:
            repo.save_exam(changed)
        except Exception as exc:
            repo.move_exam_folder(new_folder, old_folder)
            messagebox.showerror("Klausurdaten nicht gespeichert", f"{exc}\n\nDer Ordner heißt wieder „{old_folder.name}“.")
            return None
        updated = repo.load_exam(new_file)
        after_payload = updated.to_dict()
        self._record_history_action(
            description=f"Klausurordner umbenannt: {old_folder.name} → {new_folder.name}",
            undo=lambda: self._replay_exam_folder_move(new_folder, old_folder, before_payload),
            redo=lambda: self._replay_exam_folder_move(old_folder, new_folder, after_payload),
            context="lifecycle",
        )
        self.refresh_exam_overview()
        self._app.sync_current_exam_from_repository()
        self._app.set_status(f"Klausurordner umbenannt: {new_folder.name}")
        return updated

    def _replay_exam_folder_move(self, source: Path, target: Path, payload: dict[str, object]) -> None:
        """Undo/redo of a folder rename: release open files, rename, write the recorded exam payload there."""
        self._app.release_exam_files()
        exam_file = self._deps.exam_repository.move_exam_folder(source, target)
        self._write_exam_payload(exam_file, payload)
