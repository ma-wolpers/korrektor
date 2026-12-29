"""Scan-Werkstatt "Originale wiederherstellen…": back to the state before an earlier PDF step, also after a restart."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from bw_gui.files import OnExisting, copy_file, delete_file

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.ui_intent_controller_pdf_replacement import replacement_temp_path
from korrektor.core.domain.evaluation_snapshot import evaluation_digests
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.restore_state import evaluated_since, lost_by_restoring, restored_exam
from korrektor.infrastructure.pdf.page_counts import page_count_mismatches
from korrektor.infrastructure.pdf.pdf_replacement import ScanWorkshopApplyError
from korrektor.infrastructure.pdf.restore_points import MissingBackupError, RestorePoint, SavedVersion, list_restore_points, pdfs_before, saved_versions


class RestoreRefused(Exception):
    """Restoring this state is not possible; the message is German text for the user."""


@dataclass(frozen=True)
class RestorePlan:
    """What restoring would do (nothing is changed yet).

    Attributes:
        exam: The exam afterwards.
        sources: ``{working PDF: file with its original}``.
        names: Display names of the persons whose PDFs come back.
        lost: German lines for what is gone afterwards.
        description: Undo text.
    """

    exam: ExamProject
    sources: dict[Path, Path]
    names: tuple[str, ...]
    lost: tuple[str, ...]
    description: str


class UiIntentControllerRestoreMixin:
    """List, plan and run a restore; it is an ordinary PDF swap, so it can be undone and is itself a restore point."""

    def restore_points(self, *, exam: ExamProject) -> list[RestorePoint]:
        """The states ``exam`` can go back to, oldest first (`restore_points.list_restore_points`)."""
        return list_restore_points(Path(exam.folder_path), exam.exam_id)

    def saved_versions(self, *, exam: ExamProject, student_id: str) -> list[SavedVersion]:
        """Earlier versions of one person's PDF, oldest first (`restore_points.saved_versions`)."""
        return saved_versions(self.restore_points(exam=exam), student_id)

    def plan_restore(self, *, exam: ExamProject, points: Sequence[RestorePoint]) -> RestorePlan:
        """Plan going back to the state before ``points[0]``.

        Args:
            exam: The open exam.
            points: The wanted restore point and all later ones, oldest first.

        Raises:
            RestoreRefused: Something was corrected since, an original is
                missing, or PDFs and exam data would not fit each other.
        """
        point, folder = points[0], Path(exam.folder_path)
        scores = self._deps.score_repository.load_scores(exam=exam)
        steps = [(item.evaluation_before, item.evaluation_after) for item in points]
        if corrected := evaluated_since(steps, evaluation_digests(exam, scores), exam.students):
            raise RestoreRefused(
                "Seit diesem Stand wurde schon korrigiert. Beim Wiederherstellen ginge das verloren oder läge auf falschen Seiten:\n"
                + bullet_listing(corrected)
            )
        try:
            source_by_student = pdfs_before(points, folder, exam.students)
        except MissingBackupError as exc:
            raise RestoreRefused("Die gesicherten Originale fehlen oder sind beschädigt bei:\n" + bullet_listing(exc.names)) from exc
        try:
            then = self._deps.exam_repository.exam_from_payload(dict(point.exam), self._deps.exam_repository.exam_file_for(exam))
        except ValueError as exc:
            raise RestoreRefused(f"Der gesicherte Klausurstand ist nicht lesbar:\n{exc}") from exc
        restored = restored_exam(then, exam)
        if mismatches := page_count_mismatches(folder, restored.students, source_by_student):
            raise RestoreRefused("PDFs und Klausurdaten passen für diesen Stand nicht zusammen:\n" + bullet_listing([item.text() for item in mismatches]))
        changed = [student for student in exam.students if student.student_id in source_by_student]
        return RestorePlan(
            exam=restored,
            sources={folder / student.pdf_filename: source_by_student[student.student_id] for student in changed},
            names=tuple(student.display_name for student in changed),
            lost=tuple(lost_by_restoring(restored, exam)),
            description=f"Stand vor {point.label()} wiederhergestellt",
        )

    def restore_immediate(self, *, exam: ExamProject, plan: RestorePlan) -> ExamProject | None:
        """Copy the originals back and save the exam that belongs to them, as one undo step; ``None`` = failed (reported)."""
        temp_by_target: dict[Path, Path] = {}
        try:
            for target, source in plan.sources.items():
                temp_by_target[target] = replacement_temp_path(target)
                copy_file(source, temp_by_target[target], on_existing=OnExisting.REPLACE, preserve_metadata=False)
            updated, _backup = self._swap_pdfs_and_save(
                before_payload=exam.to_dict(), exam=plan.exam, temp_by_target=temp_by_target, description=plan.description,
                from_scan_workshop=True,
            )
        except Exception as exc:
            leftovers = exc.leftover_files if isinstance(exc, ScanWorkshopApplyError) else []
            for temp in temp_by_target.values():
                delete_file(temp, missing_ok=True)
            rest = "Diese Dateien bitte prüfen:\n" + "\n".join(map(str, leftovers)) if leftovers else "Es wurde nichts verändert."
            messagebox.showerror("Originale wiederherstellen", f"Das Wiederherstellen ist fehlgeschlagen:\n{exc}\n\n{rest}")
            return None
        self._app.set_status(plan.description)
        return updated
