"""'Klausurdaten bearbeiten': name, Kurs, Klasse, Fach, Abschlussprüfung, Blattwerk-Klausur and the exam folder stay changeable - every change undoable."""

from __future__ import annotations

from pathlib import Path

from bw_gui.files import FileServiceError

from korrektor.adapters.gui import blattwerk_texts
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.catalog_sync import tick_scores
from korrektor.core.domain.exam_details import ExamDetails
from korrektor.core.domain.models import ExamProject
from korrektor.infrastructure.repositories.csv_score_repository import SCORES_FILENAME


class UiIntentControllerExamDetailsMixin:
    """Edit the descriptive data of an exam and rename its folder (user rule: entered data is always changeable).

    History contract:

    - Only the details changed: a "content" step with exam payload
      snapshots (`_record_exam_payload_action`); the open view stays as it is.
    - Folder renamed: a "lifecycle" step that replays the rename and writes
      the full exam payload at the destination (`_replay_exam_folder_move`).
      Undo is strictly LIFO, so older history entries that still name the
      old folder only run again after this step was undone - when the
      folder is back at its old place.
    """

    def edit_exam_details_immediate(
        self, *, exam: ExamProject, details: ExamDetails, folder_name: str, catalog_link: CatalogLink | None = None
    ) -> ExamProject | None:
        """Save new details and, if ``folder_name`` differs, rename the exam folder; ``None`` = failed or unchanged.

        ``folder_name`` must already be a valid folder name (the form checks it
        with `folder_name_problem`); an existing other folder of that name is
        refused here again (`move_exam_folder`).

        Blattwerk-Klausur: if ``details.catalog_path`` differs from the
        linked one, ``catalog_link`` is the newly read link (``None`` = removed);
        the changes are shown and decided in `_exam_with_catalog` (cancel =
        nothing is saved) and saved in the same undo step as the other details.
        A new link with a missing or outdated layout gets its notice after saving
        (`_report_layout`).
        """
        details = details.stripped()
        old_folder = Path(exam.folder_path)
        new_folder = old_folder.with_name(folder_name.strip())
        moves = new_folder.name != old_folder.name
        if details == ExamDetails.of(exam) and not moves:
            self._app.set_status("Klausurdaten unverändert")
            return None
        before_payload = exam.to_dict()
        changed = details.applied_to(exam)
        new_link = catalog_link if details.catalog_path != ExamDetails.of(exam).catalog_path else None
        if details.catalog_path != ExamDetails.of(exam).catalog_path:
            changed = self._exam_with_catalog(changed, catalog_link, title=blattwerk_texts.LINK_TITLE)
            if changed is None:
                return None
        if moves:
            moved = self._move_exam_folder_with_details(changed, old_folder, new_folder, before_payload)
            if moved is not None:
                self._report_layout(new_link)
            return moved
        saved = self._save_exam_with_tick_scores(changed, before_payload=before_payload, description=f"Klausurdaten geändert: {changed.exam_name}")
        if saved is None:
            return None
        updated, _rescored = saved
        self.refresh_exam_overview()
        self._app.set_status(f"Klausurdaten gespeichert: {updated.exam_name}")
        self._report_layout(new_link)
        return updated

    def _move_exam_folder_with_details(
        self, changed: ExamProject, old_folder: Path, new_folder: Path, before_payload: dict[str, object]
    ) -> ExamProject | None:
        """Rename the folder, save ``changed`` there and record one lifecycle step; roll back on a failed save.

        A new Blattwerk catalog may move ticks: the points they now give
        (`tick_scores`) are written into the moved score CSV, and the step
        replays the CSV text together with the exam payload.
        """
        repo = self._deps.exam_repository
        self._app.release_exam_files()
        try:
            new_file = repo.move_exam_folder(old_folder, new_folder)
        except FileServiceError as exc:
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
        entries = tick_scores(updated, self._deps.score_repository.load_scores(exam=updated))
        _score_file, before_csv, after_csv = self._write_scores_csv(exam=updated, entries=entries)
        self._record_history_action(
            description=f"Klausurordner umbenannt: {old_folder.name} → {new_folder.name}",
            undo=lambda: self._replay_exam_folder_move(new_folder, old_folder, before_payload, before_csv),
            redo=lambda: self._replay_exam_folder_move(old_folder, new_folder, after_payload, after_csv),
            context="lifecycle",
        )
        self.refresh_exam_overview()
        self._app.sync_current_exam_from_repository()
        self._app.set_status(f"Klausurordner umbenannt: {new_folder.name}")
        return updated

    def _replay_exam_folder_move(self, source: Path, target: Path, payload: dict[str, object], score_bytes: bytes | None) -> None:
        """Undo/redo of a folder rename: release open files, rename, write the recorded exam payload and score CSV there.

        ``score_bytes`` is the score file's content recorded for that side of the
        step (``None`` = no file). Undo is LIFO, so the file then holds
        exactly the other side's text and rewriting it is safe; without a
        score change both sides are equal.
        """
        self._app.release_exam_files()
        exam_file = self._deps.exam_repository.move_exam_folder(source, target)
        self._write_exam_payload(exam_file, payload)
        self._restore_bytes(exam_file.parent / SCORES_FILENAME, score_bytes)
