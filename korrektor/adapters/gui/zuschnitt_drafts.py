"""Open Zuschnitt drafts: where they lie, whether they still fit the exam, the texts about them.

A draft (`DraftRegion`) is a box drawn in Zuschnitt Schritt 1 or 2 whose
tasks are not saved yet. It lives only in the window's memory
(`MainWindowBase._draft_regions`), never in the exam file, because a saved
region always has at least one task (`validation.validate_regions`).

Lifecycle (binding, see docs/ARCHITEKTUR.md "Zuschnitt"):

* Leaving the task field with an empty editor keeps the draft without a
  message (`MainWindowRegionFormMixin._commit_reading_fields_once`); so does
  a bare letter whose task number is still missing (`codes_without_number`)
  and an unconfirmed suggestion of "Aufgaben erkennen" (`zuschnitt_suggestions`).
* What is typed for a draft stays with it (``DraftRegion.typed_text``,
  `MainWindowZuschnittDraftsMixin._remember_draft_text`), also when saving
  rejected it: selecting another region, drawing the next box or turning
  the page no longer loses it.
* "Zuschnitt abschließen" is refused while drafts are open and lists them
  (`MainWindowReadingMixin._finish_reading_mode`).
* Closing the exam or the program asks first and discards them only on
  "Ja" (`MainWindowZuschnittDraftsMixin._confirm_discard_drafts`).
* Drawing, moving, redrawing and deleting a draft are undo steps
  (`MainWindowZuschnittDraftsMixin._change_draft`). Undo restores where the
  draft lies and whether it exists; the typed text stays with it. Saving is
  one step for both: Strg+Z removes the region and brings the draft back.
  Discarding the drafts drops their steps too (`_discard_drafts`).
* Reloading the same exam (undo/redo of a lifecycle step) keeps every draft
  that can still lie where it was (`drafts_still_placeable`).

GRENZE: drafts do not survive a restart of the program; the question on
closing is the only protection.
GRENZE: creating or adopting another exam while the current one has open
drafts ("Neue Klausur", "Klausur übernehmen" from the detail view) opens it
directly through `open_exam_detail`, which cannot be cancelled any more -
those drafts are dropped without the question. (Pending Scan-Werkstatt edits
are safer: the menu refuses to start while there are any. Only edits made
while the import wizard of a new exam is already open share this gap.)
"""

from __future__ import annotations

import re
from typing import Mapping

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.listing_texts import bullet_listing
from korrektor.adapters.gui.main_window_types import DraftPlace, DraftRegion
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.models import ExamProject
from korrektor.core.domain.region_edit import region_placement_error

LOST_DRAFTS_TEXT = "Diese Bereiche haben noch keine gespeicherten Aufgaben und gehen verloren:"
"""Heading above the listing of drafts that closing the exam drops."""

OPEN_DRAFT_HINT = "Bereich bleibt offen, bis Aufgaben eingetragen sind – „Zuschnitt abschließen“ erinnert daran."

MISSING_NUMBER_HINT = "Aufgabennummer fehlt bei {codes} – der Bereich bleibt offen, z. B. 2{first} eintragen."


def _draft_label(draft: DraftRegion) -> str:
    """The draft's display label (``C``), or ``?`` for a draft without one."""
    return draft.area_codes[0] if draft.area_codes and draft.area_codes[0].strip() else "?"


def one_line_tasks(text: str) -> str:
    """``text`` of the task editor as one line: entries split at ``;`` or line breaks, joined with ``"; "``.

    A draft's ``typed_text`` comes from either editor mode (form mode has one
    entry per line); this is how it is shown in the quick entry and in the
    region list. The task parser splits at both separators, so the meaning
    stays the same - the text itself is not parsed or corrected here.
    """
    return "; ".join(part.strip() for part in re.split(r"[;\n]", text) if part.strip())


def open_draft_lines(exam: ExamProject, drafts: Mapping[str, DraftRegion]) -> list[str]:
    """One line per open draft, saying where it lies: Superseiten first by page, then Einzelseiten by person and page.

    Args:
        exam: The open exam; it names the person of an Einzelseiten draft
            (``StudentExam.display_name`` via ``pdf_filename``).
        drafts: ``MainWindowBase._draft_regions`` (id -> draft).

    Returns:
        Lines like ``Superseite S. 2: Bereich C`` and
        ``Einzelseite Mia Muster, S. 5: Bereich F``. A draft whose PDF the
        exam no longer knows is named by its file name.
    """
    names = {student.pdf_filename: student.display_name for student in exam.students}
    superseiten = sorted((d for d in drafts.values() if not d.student_pdf), key=lambda d: (d.page_number, _draft_label(d)))
    einzelseiten = sorted(
        (d for d in drafts.values() if d.student_pdf),
        key=lambda d: (names.get(d.student_pdf, d.student_pdf).casefold(), d.page_number, _draft_label(d)),
    )
    lines = [f"Superseite S. {d.page_number}: Bereich {_draft_label(d)}" for d in superseiten]
    lines += [
        f"Einzelseite {names.get(d.student_pdf, d.student_pdf)}, S. {d.page_number}: Bereich {_draft_label(d)}"
        for d in einzelseiten
    ]
    return lines


def drafts_still_placeable(exam: ExamProject, drafts: Mapping[str, DraftRegion]) -> tuple[dict[str, DraftRegion], int]:
    """Split ``drafts`` into those that may still lie where they were in ``exam`` and the count of the rest.

    Used when the same exam is loaded again (undo/redo, see
    `MainWindowOverviewMixin.open_exam_detail`): an Einzelseiten draft of a
    person removed meanwhile, or a Superseiten draft on a page not every
    person has any more, cannot become a region and is dropped. The rule is
    the one saving applies (`region_placement_error`, rule A4).

    Returns:
        ``(kept, dropped_count)``; ``kept`` keeps the ids and order of ``drafts``.
    """
    kept = {draft_id: draft for draft_id, draft in drafts.items() if region_placement_error(exam, draft.student_pdf, draft.page_number) is None}
    return kept, len(drafts) - len(kept)


class MainWindowZuschnittDraftsMixin:
    """Window side of the draft lifecycle: change drafts undoably, keep typed text, refuse "Zuschnitt abschließen", ask before discarding, keep on reload."""

    def _draft_change(self, draft: DraftRegion, place: DraftPlace | None) -> StepPart:
        """The change "``draft`` lies at ``place``" (``None`` = is gone) and its undo; nothing happens yet.

        Every change of `_draft_regions` by the user goes through the returned
        part: ``redo()`` makes it, `_change_draft` records it as a step, saving
        hands it to `upsert_region_immediate` (``beside``). It works on the
        draft object itself, so a draft that comes back has the text typed for
        it. In another exam (steps of a saved region outlive closing it) it
        does nothing.
        """
        exam_id = self._current_exam.exam_id
        before = draft.place if draft.draft_id in self._draft_regions else None

        def put(target: DraftPlace | None) -> None:
            if self._current_exam is None or self._current_exam.exam_id != exam_id:
                return
            if target is None:
                self._draft_regions.pop(draft.draft_id, None)
                return
            draft.student_pdf, draft.page_number, draft.box = target
            self._draft_regions[draft.draft_id] = draft

        return StepPart(undo=lambda: put(before), redo=lambda: put(place))

    def _change_draft(self, draft: DraftRegion, place: DraftPlace | None, action: str) -> None:
        """Draw, move or delete (``place=None``) a draft as one undo step named ``"<action>: <label>"`` (no step if it lies there)."""
        if draft.draft_id in self._draft_regions and draft.place == place:
            return
        part = self._draft_change(draft, place)
        part.redo()
        description = f"{action}: {_draft_label(draft)}"
        self._controller.record_draft_step(description, part)
        self._status_var.set(description)

    def _discard_drafts(self) -> None:
        """The exam is closed or another one opened: its open drafts and their undo steps go."""
        self._draft_regions.clear()
        self._forget_read_pages()
        if self._controller is not None:
            self._controller.forget_draft_steps()

    def _remember_draft_text(self) -> None:
        """Copy the task editor's current text into the selected draft (no-op unless a draft is selected).

        Called on every change of either editor mode (a trace on the quick
        entry's variable, bw-gui ``on_text_modified`` on the form text - both
        also see paste and undo), at the end of every write to the editor
        (`_write_task_editor`; in form mode the trace fires before the form
        text is written) and at the start of each commit attempt. So the draft
        always holds what its editor shows, whichever way the selection
        moves on: a click in the region list (Tk reports leaving the field
        first, the commit may reject the text, then the selection changes),
        a newly drawn box, a page change or an undo reload - none of them
        needs its own rescue. Requires the invariant every selection change
        keeps: ``_selected_region_id`` names the item the editor shows.
        """
        if self._selected_region_kind != "draft" or self._selected_region_id is None:
            return
        draft = self._draft_regions.get(self._selected_region_id)
        if draft is not None:
            draft.typed_text = self._task_editor_text()

    def _open_drafts_listing(self) -> str | None:
        """Bullet list of the open drafts (`open_draft_lines`), or ``None`` without an exam or drafts."""
        if self._current_exam is None or not self._draft_regions:
            return None
        return bullet_listing(open_draft_lines(self._current_exam, self._draft_regions))

    def _refuse_finish_with_open_drafts(self) -> bool:
        """Show why "Zuschnitt abschließen" is not possible yet; ``True`` = refused (drafts are open).

        One error dialog, no question: the drafts must get tasks or be
        deleted first. The check for missing Standardseiten in
        `finish_reading_mode` only follows once no draft is open, so the
        user never gets two dialogs in a row.
        """
        listing = self._open_drafts_listing()
        if listing is None:
            return False
        messagebox.showerror(
            "Zuschnitt nicht abgeschlossen",
            "Diese Bereiche haben noch keine gespeicherten Aufgaben:\n"
            f"{listing}\n\nBitte Aufgaben eintragen oder den Bereich löschen."
            + ("\nVorschläge: in Schritt 2 „Seite übernehmen“ oder „Vorschläge verwerfen“." if self._unconfirmed_on() else ""),
        )
        return True

    def _confirm_discard_drafts(self) -> bool:
        """Ask before open drafts are lost (closing the exam or the program); ``True`` = go on.

        Without drafts there is no question. On "Ja" the caller discards
        them as part of its own reset; on "Nein" it must stop, so the
        drafts and the open exam stay as they are.
        """
        listing = self._open_drafts_listing()
        if listing is None:
            return True
        return bool(
            messagebox.askyesno(
                "Offene Bereiche verwerfen?",
                f"{LOST_DRAFTS_TEXT}\n{listing}\n\nTrotzdem schließen?",
            )
        )

    def _on_close_requested(self) -> bool:
        """``on_close`` of the main window (close button and "Beenden"): ask about unsaved work, then the PDF flush.

        ``False`` cancels closing (bw-gui ``AppShell`` contract), so "Nein"
        keeps the program open with its drafts and Werkstatt edits. Otherwise
        `_on_main_window_close` writes pending PDFs and never blocks.
        """
        if not self._confirm_closing_exam():
            return False
        self._learn_from_open_exam()
        self._cancel_auto_zuschnitt()
        self._cancel_learning()
        self._flush_window_geometry()  # „Fenstergröße merken“: the size at closing
        return self._on_main_window_close()

    def _keep_placeable_drafts(self, exam: ExamProject) -> None:
        """On reloading the same exam: keep the drafts that still fit ``exam``, name dropped ones in the status line."""
        self._forget_read_pages()
        self._draft_regions, dropped = drafts_still_placeable(exam, self._draft_regions)
        if dropped:
            self._status_var.set(f"{dropped} offene(r) Bereich(e) passen nicht mehr zur Klausur und wurden verworfen.")
