"""Blattwerk addon in the controller: link, unlink and re-read a Blattwerk exam - never silently, always undoable.

`_exam_with_catalog` is the one decision step for a new catalog (first
link from the exam form and "Aus Blattwerk neu einlesen"): it compares
(`catalog_sync.catalog_changes`), asks which new expectation a ticked old
one is (`blattwerk_remap_form.ask_remap`, only when a ticked expectation is
no longer word-identical), shows what changes and lets the user choose
whether the exam's points follow Blattwerk. Removing the link with ticks
present asks first. A link whose printed layout is missing or outdated gets
**one** notice after saving (`_report_layout`), with the jump to the source.

Saving: after a new catalog the points follow the moved ticks
(`catalog_sync.tick_scores`), so the exam and the score CSV are saved as
**one** undo step - `_save_exam_with_tick_scores` here, or the folder-move
step of `edit_exam_details_immediate`.
"""

from __future__ import annotations

from pathlib import Path

from korrektor.adapters.gui import blattwerk_texts as texts
from korrektor.adapters.gui.catalog_link_reader import read_link
from korrektor.adapters.gui.blattwerk_remap_form import ask_remap
from korrektor.adapters.gui.dialog_services import choicedialog, messagebox
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.catalog_link import CatalogLink
from korrektor.core.domain.grading_catalog import CatalogError
from korrektor.core.domain.catalog_sync import apply_catalog, catalog_changes, tick_scores, unlink, with_answers
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.print_layout import STATUS_OK
from korrektor.core.ports.catalog_source import CatalogSourceError
from bw_gui.files import query
from bw_gui.dialogs import ChoiceOption

_TAKE, _KEEP, _APPLY, _OPEN, _LATER = "take", "keep", "apply", "open", "later"


class UiIntentControllerBlattwerkMixin:
    """Link/unlink/re-read the Blattwerk exam of an exam (see module docstring)."""

    def _exam_with_catalog(self, exam: ExamProject, link: CatalogLink | None, *, title: str) -> ExamProject | None:
        """``exam`` with ``link`` (``None`` = remove) after the user's decisions; ``None`` = cancelled, nothing changes.

        Unchanged link (same source, catalog and layouts, `CatalogLink.reads_the_same_as`)
        returns ``exam`` itself; a link that differs only in its layout is taken without
        a question (nothing about the grading changes).
        Order: the mapping questions first (their answers decide what the
        overview says about ticks), then the overview with the points choice.
        Cancelling either dialog cancels everything.
        """
        current = exam.catalog_link
        if link is None:
            if current is None:
                return exam
            tick_count = sum(len(codes) for codes in exam.expectation_ticks.values())
            if tick_count and not messagebox.askyesno(title, texts.unlink_text(tick_count)):
                return None
            return unlink(exam)
        if link.reads_the_same_as(current):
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
        self, changed: ExamProject, *, before_payload: dict, description: str, first: StepPart | None = None
    ) -> tuple[ExamProject, int] | None:
        """Save ``changed`` and the points its ticks now give (`tick_scores`) as one undo step.

        Returns ``(reloaded exam, number of recomputed scores)`` or ``None``.

        Without differing points it is a plain exam step
        (`_record_exam_payload_action`); otherwise the score CSV is written
        through `_write_scores_csv` and recorded together with the exam
        (`_record_score_action`), like a tick. ``None`` = saving failed
        (message shown by `_save_exam_guarded`).

        ``first`` is a change that belongs to the same step but lives in
        another file (the edited `.kbw`). It is done here before everything
        else, taken back if saving fails, and undone/redone with the step.

        Raises:
            Exception: Whatever ``first`` raises when it refuses, or a failed
                write of the score CSV; the files are as before then.
        """
        if first is not None:
            first.redo()
        try:
            saved = self._write_exam_with_tick_scores(changed, before_payload=before_payload, description=description, first=first)
        except Exception:
            if first is not None:
                first.undo()
            raise
        if saved is None and first is not None:
            first.undo()
        return saved

    def _write_exam_with_tick_scores(
        self, changed: ExamProject, *, before_payload: dict, description: str, first: StepPart | None
    ) -> tuple[ExamProject, int] | None:
        """Write the exam, then the scores, and record the step (`_save_exam_with_tick_scores`)."""
        exam_file = self._save_exam_guarded(changed)
        if exam_file is None:
            return None
        updated = self._deps.exam_repository.load_exam(exam_file)
        entries = tick_scores(updated, self._deps.score_repository.load_scores(exam=updated))
        if not entries:
            self._record_exam_payload_action(
                description=description, exam_id=updated.exam_id, before_payload=before_payload,
                after_payload=updated.to_dict(), first=first,
            )
            return updated, 0
        csv_before = self._read_bytes_or_none(self._score_file(updated))
        try:
            score_file, before_csv, after_csv = self._write_scores_csv(exam=updated, entries=entries)
        except Exception:
            self._write_exam_payload(exam_file, before_payload)
            if self._read_bytes_or_none(self._score_file(updated)) != csv_before:
                self._restore_bytes(self._score_file(updated), csv_before)
            raise
        self._record_score_action(
            description=description,
            score_file=score_file,
            csv_snapshots=(before_csv, after_csv),
            exam_payloads=(exam_file, before_payload, updated.to_dict()),
            first=first,
        )
        return updated, len(entries)

    def reload_blattwerk_immediate(self, *, exam: ExamProject) -> ExamProject | None:
        """"Aus Blattwerk neu einlesen": read the linked `.kbw` again, decide the changes, save as one undo step.

        Returns the saved exam, or ``None`` if there is no source (Korrektor on its own:
        the menu item is hidden then), no link, the file cannot be read (message shown),
        nothing changed or the user cancelled.
        Moved ticks keep their points in step (`_save_exam_with_tick_scores`).
        """
        catalog_source = self._deps.catalog_source
        if catalog_source is None:
            return None
        source = self._linked_kbw(exam, title=texts.RELOAD_TITLE)
        if source is None:
            return None
        try:
            link = read_link(source, catalog_source)
        except (CatalogSourceError, CatalogError) as exc:
            messagebox.showerror(texts.RELOAD_TITLE, str(exc))
            return None
        if link.reads_the_same_as(exam.catalog_link):
            self._app.set_status(texts.UNCHANGED_TEXT)
            self._report_layout(link)
            return None
        return self._take_new_catalog(exam, link)

    def _report_layout(self, link: CatalogLink | None) -> None:
        """At most one notice after linking or re-reading: the printed exam's layout is missing or outdated.

        Silent when the source gave no layout or it is fine. "In Blattwerk öffnen" asks
        the source to show the file (`CatalogSource.open_source`) only after the dialog
        has closed (port contract: never under a modal dialog).
        """
        layout = link.layout if link is not None else None
        catalog_source = self._deps.catalog_source
        if layout is None or layout.status == STATUS_OK or catalog_source is None:
            return
        options = (
            ChoiceOption(_OPEN, texts.LAYOUT_OPEN_LABEL, texts.LAYOUT_OPEN_DETAIL, emphasized=True),
            ChoiceOption(_LATER, texts.LAYOUT_LATER_LABEL),
        )
        if choicedialog.askchoice(texts.LAYOUT_TITLE, texts.layout_notice_text(layout.message), options) == _OPEN:
            catalog_source.open_source(link.source)

    def _linked_kbw(self, exam: ExamProject, *, title: str) -> str | None:
        """Path of the linked `.kbw`, or ``None`` with a message if there is no link or the file is missing."""
        if exam.catalog_link is None:
            messagebox.showinfo(title, texts.NO_LINK_TEXT)
            return None
        source = exam.catalog_link.source
        if not query.is_file(source):
            messagebox.showerror(title, f"Die Blattwerk-Klausur fehlt:\n{source}\n\nEinen anderen Pfad wählst du unter Klausur → Klausurdaten bearbeiten….")
            return None
        return source

    def _take_new_catalog(self, exam: ExamProject, link: CatalogLink) -> ExamProject | None:
        """Decide and save the changes of the re-read file ``link`` as one undo step; ``None`` if cancelled or not saved.

        Shared by "Aus Blattwerk neu einlesen" and the start of editing a file that changed meanwhile.
        """
        changed = self._exam_with_catalog(exam, link, title=texts.RELOAD_TITLE)
        if changed is None:
            return None
        saved = self._save_exam_with_tick_scores(changed, before_payload=exam.to_dict(), description="Aus Blattwerk neu eingelesen")
        if saved is None:
            return None
        updated, rescored = saved
        self._app.set_status(texts.reloaded_status(Path(link.source).name, rescored))
        self._report_layout(link)
        return updated
