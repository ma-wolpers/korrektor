"""Blattwerk addon in the controller: link, unlink and re-read a Blattwerk exam - never silently, always undoable.

`_exam_with_blattwerk` is the one decision step for a new catalog (first
link from the exam form and "Aus Blattwerk neu einlesen"): it compares
(`blattwerk_sync.catalog_changes`), asks which new expectation a ticked old
one is (`blattwerk_remap_form.ask_remap`, only when a ticked expectation is
no longer word-identical), shows what changes and lets the user choose
whether the exam's points follow Blattwerk. Removing the link with ticks
present asks first.

Saving: after a new catalog the points follow the moved ticks
(`blattwerk_sync.tick_scores`), so the exam and the score CSV are saved as
**one** undo step - `_save_exam_with_tick_scores` here, or the folder-move
step of `edit_exam_details_immediate`.
"""

from __future__ import annotations

from pathlib import Path

from korrektor.adapters.gui import blattwerk_texts as texts
from korrektor.adapters.gui.blattwerk_link_reader import read_link
from korrektor.adapters.gui.blattwerk_remap_form import ask_remap
from korrektor.adapters.gui.dialog_services import choicedialog, messagebox
from korrektor.core.domain.blattwerk_catalog import BlattwerkLink, CatalogError
from korrektor.core.domain.blattwerk_sync import apply_catalog, catalog_changes, tick_scores, unlink, with_answers
from korrektor.core.domain.models import ExamProject
from korrektor.infrastructure.blattwerk.blattwerk_bridge import BlattwerkUnavailable
from bw_gui.files import query
from bw_gui.dialogs import ChoiceOption

_TAKE, _KEEP, _APPLY = "take", "keep", "apply"


class UiIntentControllerBlattwerkMixin:
    """Link/unlink/re-read the Blattwerk exam of an exam (see module docstring)."""

    def _exam_with_blattwerk(self, exam: ExamProject, link: BlattwerkLink | None, *, title: str) -> ExamProject | None:
        """``exam`` with ``link`` (``None`` = remove) after the user's decisions; ``None`` = cancelled, nothing changes.

        Unchanged link (same source, same manifest) returns ``exam`` itself.
        Order: the mapping questions first (their answers decide what the
        overview says about ticks), then the overview with the points choice.
        Cancelling either dialog cancels everything.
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
        if changes.questions:
            answers = ask_remap(title, changes.questions, link.catalog)
            if answers is None:
                return None
            changes = with_answers(changes, answers)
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

    def _save_exam_with_tick_scores(
        self, changed: ExamProject, *, before_payload: dict, description: str
    ) -> tuple[ExamProject, int] | None:
        """Save ``changed`` and the points its ticks now give (`tick_scores`) as one undo step.

        Returns ``(reloaded exam, number of recomputed scores)`` or ``None``.

        Without differing points it is a plain exam step
        (`_record_exam_payload_action`); otherwise the score CSV is written
        through `_write_scores_csv` and recorded together with the exam
        (`_record_score_action`), like a tick. ``None`` = saving failed
        (message shown by `_save_exam_guarded`).
        """
        exam_file = self._save_exam_guarded(changed)
        if exam_file is None:
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        entries = tick_scores(updated, self._deps.score_repository.load_scores(exam=updated))
        if not entries:
            self._record_exam_payload_action(
                description=description, exam_id=updated.exam_id, before_payload=before_payload, after_payload=updated.to_dict()
            )
            return updated, 0
        score_file, before_csv, after_csv = self._write_scores_csv(exam=updated, entries=entries)
        self._record_score_action(
            description=description,
            score_file=score_file,
            csv_snapshots=(before_csv, after_csv),
            exam_payloads=(exam_file, before_payload, updated.to_dict()),
        )
        return updated, len(entries)

    def reload_blattwerk_immediate(self, *, exam: ExamProject) -> ExamProject | None:
        """"Aus Blattwerk neu einlesen": read the linked `.kbw` again, decide the changes, save as one undo step.

        Returns the saved exam, or ``None`` if there is no link, the file
        cannot be read (message shown), nothing changed or the user cancelled.
        Moved ticks keep their points in step (`_save_exam_with_tick_scores`).
        """
        if exam.blattwerk is None:
            messagebox.showinfo(texts.RELOAD_TITLE, texts.NO_LINK_TEXT)
            return None
        source = exam.blattwerk.source
        if not query.is_file(source):
            messagebox.showerror(texts.RELOAD_TITLE, f"Die Blattwerk-Klausur fehlt:\n{source}\n\nEinen anderen Pfad wählst du unter Klausur → Klausurdaten bearbeiten….")
            return None
        try:
            link = read_link(source, self._deps.blattwerk)
        except (BlattwerkUnavailable, CatalogError) as exc:
            messagebox.showerror(texts.RELOAD_TITLE, str(exc))
            return None
        if link.manifest == exam.blattwerk.manifest:
            self._app.set_status(texts.UNCHANGED_TEXT)
            return None
        changed = self._exam_with_blattwerk(exam, link, title=texts.RELOAD_TITLE)
        if changed is None:
            return None
        saved = self._save_exam_with_tick_scores(changed, before_payload=exam.to_dict(), description="Aus Blattwerk neu eingelesen")
        if saved is None:
            return None
        updated, rescored = saved
        self._app.set_status(texts.reloaded_status(Path(source).name, rescored))
        return updated
