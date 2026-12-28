"""Edit expectations in the controller: open the `.kbw`, save the change - one undo step, nothing overwritten.

The expectations live in the `.kbw` alone; the exam holds a snapshot of
its manifest. So an edit goes through Blattwerk and comes back like a re-read
exam (`blattwerk_sync`), only that the editor knows which expectation is which:

1. `start_expectation_edit`: read the file. If it differs from the snapshot,
   re-reading it is offered first; without that there is no editing.
2. `save_expectations_immediate`: Blattwerk computes the new text and manifest
   or names what is wrong (shown in the window, the input stays). Ticks and
   scores that would change are named and confirmed **before** saving.
3. Then the `.kbw`, the exam and the score CSV are written as one step. The
   `.kbw` goes first, because it is the part that may refuse
   (`infrastructure/blattwerk/kbw_file`): saving, undo and redo write it only if it
   holds exactly the expected content.

GRENZE: Once the `.kbw` was changed in Blattwerk, an older edit can no longer
be undone (message instead of overwriting). Another exam linked to the same
`.kbw` sees the change only after "Aus Blattwerk neu einlesen", which it
offers itself before editing. PDFs already exported by Blattwerk stay as they are.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from bw_gui.files import FileServiceError, read_bytes

from korrektor.adapters.gui import blattwerk_texts as texts
from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.blattwerk_catalog import BlattwerkLink, CatalogError, catalog_from_manifest
from korrektor.core.domain.blattwerk_edit_contract import (
    EditedKbw,
    EditRefused,
    EditView,
    TargetEdit,
    edit_request,
    edited_from_answer,
    known_pairs,
    view_from_answer,
)
from korrektor.core.domain.blattwerk_sync import apply_catalog, catalog_changes, tick_scores
from korrektor.core.domain.models import ExamProject, utc_now_iso
from korrektor.infrastructure.blattwerk.blattwerk_bridge import BlattwerkUnavailable
from korrektor.infrastructure.blattwerk.kbw_file import KbwChangedError, replace_kbw, require_kbw_content


@dataclass(frozen=True, slots=True)
class KbwVersion:
    """The version of a `.kbw` being edited: its exact bytes and Blattwerk's editing view of them."""

    path: Path
    content: bytes
    view: EditView


@dataclass(frozen=True, slots=True)
class ExpectationSaveResult:
    """What came of saving: the saved ``exam``, or ``problem`` for the window (``target``/``position`` name the row).

    Neither set: cancelled, or a message was already shown; the window stays open.
    """

    exam: ExamProject | None = None
    problem: str | None = None
    target: tuple[str, bool] | None = None
    position: int | None = None


class UiIntentControllerExpectationEditMixin:
    """Edit the expectations of the linked Blattwerk exam (see module docstring)."""

    def start_expectation_edit(self, *, exam: ExamProject) -> tuple[ExamProject, KbwVersion] | None:
        """Read the linked `.kbw` for editing; ``None`` if that is not possible (message shown) or was declined.

        Returns the exam to edit, which is a re-read and saved one if the file
        had changed since it was last read.
        """
        source = self._linked_kbw(exam, title=texts.EDIT_TITLE)
        if source is None:
            return None
        try:
            content = read_bytes(source)
            view = view_from_answer(self._deps.blattwerk.read_expectations(source))
            catalog_from_manifest(view.manifest)
        except (BlattwerkUnavailable, CatalogError, FileServiceError) as exc:
            messagebox.showerror(texts.EDIT_TITLE, str(exc))
            return None
        if hashlib.sha256(content).hexdigest() != view.digest:
            messagebox.showerror(texts.EDIT_TITLE, texts.EDIT_BUSY_TEXT)
            return None
        if view.manifest != exam.blattwerk.manifest:
            if not messagebox.askyesno(texts.EDIT_TITLE, texts.EDIT_STALE_TEXT):
                return None
            reread = self._take_new_manifest(exam, BlattwerkLink(source, utc_now_iso(), view.manifest))
            if reread is None:
                return None
            exam = reread
        return exam, KbwVersion(Path(source), content, view)

    def save_expectations_immediate(
        self, *, exam: ExamProject, version: KbwVersion, edits: Sequence[TargetEdit], name: str
    ) -> ExpectationSaveResult:
        """Save ``edits`` in the `.kbw` and carry ticks and scores along, as one undo step.

        Args:
            exam: The exam from `start_expectation_edit`.
            version: The `.kbw` version the edits belong to.
            edits: The complete wanted list of every changed target.
            name: Task code for the messages and the undo step.
        """
        try:
            require_kbw_content(version.path, version.content)
            edited = edited_from_answer(self._deps.blattwerk.edit_expectations(version.path, edit_request(version.view, edits)))
            link = BlattwerkLink(exam.blattwerk.source, utc_now_iso(), edited.manifest)
            catalog = link.catalog
        except EditRefused as refusal:
            return ExpectationSaveResult(problem=str(refusal), target=refusal.target, position=refusal.position)
        except KbwChangedError:
            return ExpectationSaveResult(problem=texts.EDIT_CHANGED_TEXT)
        except (BlattwerkUnavailable, CatalogError, FileServiceError) as exc:
            return ExpectationSaveResult(problem=str(exc))
        scores = self._deps.score_repository.load_scores(exam=exam)
        changes = catalog_changes(exam, catalog, scores, known_pairs(edits))
        changed = apply_catalog(exam, link, changes, take_points=False)
        names = {student.student_id: student.display_name for student in exam.students}
        consequences = texts.edit_consequences_text(changes, tick_scores(changed, scores), scores, names)
        if consequences and not messagebox.askyesno(texts.EDIT_TITLE, consequences):
            return ExpectationSaveResult()
        try:
            require_kbw_content(version.path, version.content)
            backup_problem = self._backup_kbw(version)
            saved = self._save_exam_with_tick_scores(
                changed, before_payload=exam.to_dict(), description=f"Erwartungshorizont bearbeitet: {name}", first=_kbw_step(version, edited)
            )
        except KbwChangedError:
            return ExpectationSaveResult(problem=texts.EDIT_CHANGED_TEXT)
        except FileServiceError as exc:
            return ExpectationSaveResult(problem=str(exc))
        if saved is None:
            return ExpectationSaveResult()
        updated, rescored = saved
        self._app.set_status(texts.edited_status(name, rescored, edited.warnings, backup_problem))
        return ExpectationSaveResult(exam=updated)

    def _backup_kbw(self, version: KbwVersion) -> str | None:
        """Blattwerk's backup copy, if its setting asks for one; a failure is returned as text, saving goes on.

        Same rule as in Blattwerk's own editor (bw-gui Entscheidung 45).
        """
        if not version.view.backup:
            return None
        try:
            self._deps.blattwerk.backup(version.path)
        except BlattwerkUnavailable as exc:
            return str(exc)
        return None


def _kbw_step(version: KbwVersion, edited: EditedKbw) -> StepPart:
    """The change of the `.kbw` as undoable part: old and new content swapped, never over a foreign change."""
    new = edited.text.encode("utf-8")
    return StepPart(
        undo=lambda: replace_kbw(version.path, expected=new, content=version.content),
        redo=lambda: replace_kbw(version.path, expected=version.content, content=new),
    )
