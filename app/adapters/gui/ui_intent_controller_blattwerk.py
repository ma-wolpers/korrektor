"""Blattwerk addon in the controller: link, unlink and re-read a Blattwerk exam - never silently, always undoable.

`_exam_with_blattwerk` is the one decision step for a new catalog (first
link from the exam form and "Aus Blattwerk neu einlesen"): it compares
(`blattwerk_sync.catalog_changes`), shows what changes and lets the user
choose whether the exam's points follow Blattwerk. Removing the link with
ticks present asks first. Saving and the history step belong to the caller
(`edit_exam_details_immediate`) or to `reload_blattwerk_immediate`.
"""

from __future__ import annotations

from pathlib import Path

from app.adapters.gui import blattwerk_texts as texts
from app.adapters.gui.blattwerk_link_reader import read_link
from app.adapters.gui.dialog_services import choicedialog, messagebox
from app.core.domain.blattwerk_catalog import BlattwerkLink, CatalogError
from app.core.domain.blattwerk_sync import apply_catalog, catalog_changes, unlink
from app.core.domain.models import ExamProject
from app.infrastructure.blattwerk.blattwerk_bridge import BlattwerkUnavailable
from bw_gui.dialogs import ChoiceOption

_TAKE, _KEEP, _APPLY = "take", "keep", "apply"


class UiIntentControllerBlattwerkMixin:
    """Link/unlink/re-read the Blattwerk exam of an exam (see module docstring)."""

    def _exam_with_blattwerk(self, exam: ExamProject, link: BlattwerkLink | None, *, title: str) -> ExamProject | None:
        """``exam`` with ``link`` (``None`` = remove) after the user's decision; ``None`` = cancelled, nothing changes.

        Unchanged link (same source, same manifest) returns ``exam`` itself.
        """
        current = exam.blattwerk
        if link is None:
            if current is None:
                return exam
            tick_count = sum(len(codes) for codes in exam.expectation_ticks.values())
            if tick_count and not messagebox.askyesno(title, texts.unlink_text(tick_count)):
                return None
            return unlink(exam)
        if current is not None and current.source == link.source and current.manifest == link.manifest:
            return exam
        changes = catalog_changes(exam, link.catalog, self._deps.score_repository.load_scores(exam=exam))
        if changes.is_empty:
            return apply_catalog(exam, link, changes, take_points=False)
        names = {student.student_id: student.display_name for student in exam.students}
        text = texts.catalog_changes_text(changes, names)
        if changes.needs_decision:
            options = (
                ChoiceOption(_TAKE, "Punkte aus Blattwerk übernehmen", "Die Aufgaben dieser Klausur bekommen die Punkte aus der .kbw.", emphasized=True),
                ChoiceOption(_KEEP, "Punkte der Klausur behalten", "Die Blattwerk-Klausur wird trotzdem hinterlegt."),
            )
        else:
            options = (ChoiceOption(_APPLY, "Übernehmen", emphasized=True),)
        choice = choicedialog.askchoice(title, text, options)
        if choice is None:
            return None
        return apply_catalog(exam, link, changes, take_points=choice == _TAKE)

    def reload_blattwerk_immediate(self, *, exam: ExamProject) -> ExamProject | None:
        """"Aus Blattwerk neu einlesen": read the linked `.kbw` again, show the changes, save as one undo step.

        Returns the saved exam, or ``None`` if there is no link, the file
        cannot be read (message shown), nothing changed or the user cancelled.
        """
        if exam.blattwerk is None:
            messagebox.showinfo(texts.RELOAD_TITLE, texts.NO_LINK_TEXT)
            return None
        source = exam.blattwerk.source
        if not Path(source).is_file():
            messagebox.showerror(texts.RELOAD_TITLE, f"Die Blattwerk-Klausur fehlt:\n{source}\n\nEinen anderen Pfad wählst du unter Klausur → Klausurdaten bearbeiten….")
            return None
        try:
            link = read_link(source)
        except (BlattwerkUnavailable, CatalogError) as exc:
            messagebox.showerror(texts.RELOAD_TITLE, str(exc))
            return None
        if link.manifest == exam.blattwerk.manifest:
            self._app.set_status(texts.UNCHANGED_TEXT)
            return None
        changed = self._exam_with_blattwerk(exam, link, title=texts.RELOAD_TITLE)
        if changed is None:
            return None
        before_payload = exam.to_dict()
        exam_file = self._save_exam_guarded(changed)
        if exam_file is None:
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        self._record_exam_payload_action(
            description="Aus Blattwerk neu eingelesen",
            exam_id=updated.exam_id,
            before_payload=before_payload,
            after_payload=updated.to_dict(),
        )
        self._app.set_status(f"Aus Blattwerk neu eingelesen: {Path(source).name}")
        return updated
