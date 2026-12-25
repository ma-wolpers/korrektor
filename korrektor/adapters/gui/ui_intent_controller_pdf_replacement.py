"""The one way Korrektor replaces student PDFs together with the exam data, as one undoable step."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from bw_gui.files import delete_file

from korrektor.core.domain.evaluation_snapshot import evaluation_digests
from korrektor.core.domain.models import ExamProject
from korrektor.infrastructure.pdf.pdf_replacement import (
    ReplacementRecord,
    apply_replacements,
    new_action_dir,
    redo_replacements,
    undo_replacements,
)
from korrektor.infrastructure.pdf.restore_points import point_file, write_restore_point


def replacement_temp_path(target: Path) -> Path:
    """Where the new version of ``target`` is written before the swap (same folder, so the move is atomic)."""
    return target.with_name(f"{target.stem}.korrektor.tmp.pdf")


class UiIntentControllerPdfReplacementMixin:
    """Shared tail of the Scan-Werkstatt ("Änderungen übernehmen") and the Nachscans (Sammel-PDF into an exam).

    Order (binding): the caller has written every new version to its
    `replacement_temp_path` -> originals to ``.korrektor_originale/<aid>/roh/``,
    temp files to the real names -> save the exam (atomic). Only when
    `save_exam` returns is the step successful; any failure rolls the PDFs
    back and leaves the exam file untouched (`apply_replacements`).

    Beside the originals the exam as it was goes into ``stand.json``
    (`restore_points`), so the step can also be reversed after a restart.
    """

    def _swap_pdfs_and_save(
        self, *, before_payload: dict[str, Any], exam: ExamProject, temp_by_target: dict[Path, Path], description: str,
        context: str = "content", from_scan_workshop: bool = False,
    ) -> tuple[ExamProject, Path | None]:
        """Swap the PDFs in, save ``exam``, record the undo step.

        Undo/redo swap the files back and forth with hash checks and ask
        before each run; without any replaced file they only write the exam.

        Args:
            before_payload: Exam snapshot from before the change (for undo).
            exam: The changed exam to save.
            temp_by_target: ``{student PDF: its new version}``; may be empty.
            description: Undo text.
            context: "lifecycle" if the person list changes - then every
                window on the exam lets go of it first (`release_exam_files`);
                "content" only forgets the replaced documents.
            from_scan_workshop: The step was made in the Scan-Werkstatt, so
                Strg+Z there reaches it (`HistoryAction.scan_exam_id`).

        Returns:
            The saved exam (reloaded) and the backup folder relative to the
            exam folder (``None`` if no file was replaced).

        Raises:
            ScanWorkshopApplyError: Nothing changed except its ``leftover_files``.
        """
        repo = self._deps.exam_repository
        folder = Path(exam.folder_path)
        pdfs = [target.name for target in temp_by_target]

        def release() -> None:
            """Close cached documents (and, for a new person list, the windows) that still refer to the old files."""
            if context == "lifecycle":
                self._app.release_exam_files()
            else:
                self._app.invalidate_doc_cache(pdfs)

        release()
        saved: dict[str, Path] = {}
        action_dir = new_action_dir(folder)
        scores = self._deps.score_repository.load_scores(exam=exam)
        evaluation = (evaluation_digests(ExamProject.from_dict(before_payload), scores), evaluation_digests(exam, scores))

        def _save(records: list[ReplacementRecord]) -> None:
            """Restore point first, exam last (its save makes the step valid); a failed save takes the point away again."""
            if records:
                write_restore_point(action_dir, description=description, exam=before_payload, evaluation=evaluation, records=records)
            try:
                saved["file"] = repo.save_exam(exam)
            except Exception:
                delete_file(point_file(action_dir), missing_ok=True)
                raise

        records = apply_replacements(action_dir, temp_by_target, after=_save)
        exam_file = saved["file"]
        updated = repo.load_exam(exam_file)
        after_payload = updated.to_dict()

        def _undo() -> None:
            """Swap the originals back (hash-checked), then write the payload from before the change."""
            release()
            undo_replacements(records, after=lambda: repo.write_exam_payload(exam_file, before_payload), is_same=self._deps.own_rewrites.is_same)

        def _redo() -> None:
            """Swap the new versions back in (hash-checked), then write the payload from after the change."""
            release()
            redo_replacements(records, after=lambda: repo.write_exam_payload(exam_file, after_payload), is_same=self._deps.own_rewrites.is_same)

        backup = action_dir.relative_to(folder) if pdfs else None
        self._record_history_action(
            description=description,
            undo=_undo,
            redo=_redo,
            context=context,
            scan_exam_id=exam.exam_id if from_scan_workshop else None,
            confirm_text=(
                f"Dabei werden die PDF-Dateien von {len(pdfs)} Person(en) getauscht (Sicherungen in {backup}). Fortfahren?" if pdfs else None
            ),
        )
        self.refresh_exam_overview()
        return updated, backup
