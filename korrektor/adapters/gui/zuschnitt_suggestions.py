"""Suggested frames in the Zuschnitt: show, complete, accept and discard them.

A suggestion is an open draft (`zuschnitt_drafts`) that remembers what was
suggested (``DraftRegion.suggestion``). As long as its text and place are still
those, it is *unconfirmed* (``DraftRegion.unconfirmed``), and two rules follow:

* Moving on (another frame, page, step) does not save it, unlike a frame drawn
  by hand. Enter, a tick, any change of text or place, or "Seite übernehmen"
  confirm it.
* It may be derived again: whenever a frame of the same person is settled
  (`_settled_frames`), the texts of the others follow (`_refresh_suggestions`).
  Frames never move or come back by this, only texts change, so nothing the
  teacher deleted or arranged is touched.

The read pages (`_read_pages`) are kept until the exam is closed or loaded again.
"""

from __future__ import annotations

from korrektor.adapters.gui.main_window_types import DraftRegion
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.adapters.gui.zuschnitt_drafts import MISSING_NUMBER_HINT, OPEN_DRAFT_HINT, one_line_tasks
from korrektor.adapters.undo import StepPart
from korrektor.core.domain.catalog_tasks import reference_codes
from korrektor.core.domain.mark_regions import SuggestedRegion
from korrektor.core.domain.mark_suggestions import SettledFrame, renewed, suggest_zuschnitt
from korrektor.core.domain.region_edit import RegionEdit
from korrektor.core.domain.task_spec import TaskSpec, codes_without_number, task_sort_key

from bw_gui.contracts.events import EventResult
from bw_gui.runtime import ui, widgets

_START_TEXT = "Aufgaben erkennen…"
_STOP_TEXT = "Erkennung abbrechen"


class MainWindowZuschnittSuggestionsMixin:
    """Bar with the actions, texts that follow the settled frames, "Seite übernehmen" and "Vorschläge verwerfen"."""

    # -- bar ------------------------------------------------------------------------

    def _build_auto_bar(self) -> None:
        """Second toolbar row of Schritt 2; the actions for suggestions appear once there are any."""
        self._auto_bar = widgets.Frame(self._reading_view, style="Surface.TFrame")
        self._auto_button = widgets.Button(self._auto_bar, text=_START_TEXT, style="TButton", command=self._on_auto_button)
        self._auto_button.pack(side=ui.LEFT)
        self._attach_hover_help(self._auto_button, label="Auf allen offenen Seiten Bereiche vorschlagen – gespeichert wird erst, was du bestätigst", shortcut=None)
        self._accept_page_button = widgets.Button(self._auto_bar, text="Seite übernehmen", style="Action.Tinted.TButton", command=self._accept_page)
        self._attach_hover_help(self._accept_page_button, label="Alle Bereiche dieser Seite speichern und weiter", intent=UiIntent.DETAIL_ACCEPT_PAGE)
        self._discard_suggestions_button = widgets.Button(self._auto_bar, text="Vorschläge verwerfen", style="TButton", command=self._discard_suggestions)
        self._attach_hover_help(self._discard_suggestions_button, label="Alle Vorschläge entfernen, die du noch nicht bestätigt hast", shortcut=None)
        self._auto_bar_var = ui.StringVar(value="")
        self._auto_bar_label = widgets.Label(self._auto_bar, textvariable=self._auto_bar_var, style="Muted.TLabel")

    def _refresh_auto_bar(self) -> None:
        """Show what can be done now: stop a run, accept a page, discard suggestions."""
        self._auto_button.configure(text=_START_TEXT if self._auto_run is None else _STOP_TEXT)
        places = self._places_with_drafts()
        unconfirmed = any(draft.unconfirmed for draft in self._draft_regions.values())
        for widget, shown in (
            (self._accept_page_button, bool(places)),
            (self._discard_suggestions_button, unconfirmed),
            (self._auto_bar_label, bool(places)),
        ):
            widget.pack_forget()
            if shown:
                widget.pack(side=ui.LEFT, padx=(8, 0))
        self._auto_bar_var.set(f"Noch {len(places)} Seite(n) mit offenen Bereichen")

    def _places_with_drafts(self) -> set[tuple[str, int]]:
        """``(pdf, page)`` of all Einzelseiten that carry open frames."""
        return {(draft.student_pdf, draft.page_number) for draft in self._draft_regions.values() if draft.student_pdf}

    # -- what a draft says ----------------------------------------------------------

    def _read_draft(self, draft: DraftRegion) -> tuple[list[TaskSpec], str]:
        """The tasks of an open frame and, if it cannot be saved yet, what is missing (German; then no tasks)."""
        result = self._parse_task_editor_text(draft.typed_text)
        if result.error is not None:
            return [], result.error
        if not result.items:
            return [], OPEN_DRAFT_HINT
        if bare := self._codes_without_number(result.items):
            return [], MISSING_NUMBER_HINT.format(codes=", ".join(bare), first=bare[0])
        return list(result.items), ""

    def _codes_without_number(self, items) -> list[str]:
        """Bare letters among ``items`` that are no task of this exam (`task_spec.codes_without_number`)."""
        return codes_without_number(items, reference_codes(self._current_exam))

    def _draft_caption(self, draft: DraftRegion) -> str:
        """Tasks of an open frame for list and page, with what the teacher should look at; ``""`` for a new, empty one."""
        text = one_line_tasks(draft.typed_text)
        if not text:
            return "" if draft.suggestion is None else "Aufgabe fehlt"
        if self._codes_without_number(self._parse_task_editor_text(text).items):
            return f"{text} – Nummer fehlt"
        return f"{text} ?" if draft.unconfirmed and draft.suggestion.unsure else text

    # -- texts follow the settled frames --------------------------------------------

    def _settled_frames(self, pdf: str) -> list[SettledFrame]:
        """What is decided for one person: saved regions, and open frames with tasks of the teacher's own."""
        frames = [
            SettledFrame(region.page_number, (region.box.x0, region.box.y0, region.box.x1, region.box.y1), tuple(region.task_codes))
            for region in self._current_exam.regions
            if region.student_pdf == pdf
        ]
        for draft in self._draft_regions.values():
            if draft.student_pdf == pdf and not draft.unconfirmed:
                items = self._parse_task_editor_text(draft.typed_text).items
                frames.append(SettledFrame(draft.page_number, draft.box, tuple(item.code for item in items)))
        return frames

    def _derive_suggestions(self, pdf: str) -> list[SuggestedRegion]:
        """Suggestions for all read pages of one person around what is settled."""
        pages = [page for _number, page in sorted(self._read_pages.get(pdf, {}).items())]
        return suggest_zuschnitt(pages, sorted(reference_codes(self._current_exam), key=task_sort_key), self._settled_frames(pdf))

    def _refresh_suggestions(self) -> None:
        """Bring the texts of the unconfirmed suggestions up to date (start of `_refresh_region_editor`).

        Runs on every page turn, too, so a person is only derived again if
        something it depends on has changed (`_derived_from`).
        """
        if self._current_exam is None:
            return
        by_person: dict[str, list[DraftRegion]] = {}
        for draft in self._draft_regions.values():
            if draft.unconfirmed and draft.student_pdf in self._read_pages:
                by_person.setdefault(draft.student_pdf, []).append(draft)
        for pdf, drafts in by_person.items():
            basis = (self._settled_frames(pdf), reference_codes(self._current_exam), [draft.draft_id for draft in drafts])
            if self._derived_from.get(pdf) == basis:
                continue
            self._derived_from[pdf] = basis
            now = self._derive_suggestions(pdf)
            for draft in drafts:
                draft.suggestion = renewed(draft.suggestion, now)
                draft.typed_text = draft.suggestion.text
                if draft.draft_id == self._selected_region_id:
                    self._show_task_text_in_editor(draft.typed_text)

    def _forget_read_pages(self) -> None:
        """The exam is closed or loaded again: its scans may have changed, so end a run and forget what was read."""
        self._cancel_auto_zuschnitt()
        self._read_pages.clear()
        self._derived_from.clear()

    # -- accept and discard ---------------------------------------------------------

    def _current_place(self) -> tuple[str, int] | None:
        """``(pdf, page)`` shown in Schritt 2."""
        target = self._current_extra_target()
        return None if target is None else (target[0].pdf_filename, target[1])

    def _on_accept_page_key(self, _event: object) -> EventResult | None:
        """Strg+Enter; outside of Schritt 2 the key does nothing."""
        if self._zuschnitt_step() != "extra":
            return None
        self._accept_page()
        return EventResult.HANDLED

    def _accept_page(self) -> None:
        """Save all complete open frames of this page as one step, then go on to what is missing or to the next page."""
        if self._selected_region_id in self._draft_regions:
            self._remember_draft_text()  # saved together with the others below
        elif not self._commit_reading_fields_if_possible():
            return
        place = self._current_place()
        drafts = sorted((draft for draft in self._draft_regions.values() if draft.place[:2] == place), key=lambda draft: draft.box[1])
        read = [(draft, *self._read_draft(draft)) for draft in drafts]
        complete = [(draft, specs) for draft, specs, problem in read if not problem]
        if complete and not self._reading_commit_guard.run(lambda: self._save_drafts(complete)):
            return
        missing = next(((draft, problem) for draft, _specs, problem in read if problem), None)
        if missing is None:
            self._go_to_next_drafts()
            return
        self._select_region_by_id(missing[0].draft_id)
        self._status_var.set(missing[1])
        self._focus_reading_task_input()

    def _save_drafts(self, drafts: list[tuple[DraftRegion, list[TaskSpec]]]) -> bool:
        """Turn open frames into regions, one undo step; ``False`` = rejected or declined (nothing changed)."""
        edits = [RegionEdit(draft.student_pdf, draft.page_number, draft.box, specs, label=draft.area_codes[0]) for draft, specs in drafts]
        become_regions = StepPart.joined([self._draft_change(draft, None) for draft, _specs in drafts])
        updated = self._controller.upsert_regions_immediate(exam=self._current_exam, edits=edits, beside=become_regions)
        if updated is None:
            return False
        become_regions.redo()
        self._current_exam = updated
        self._clear_region_selection()
        self._refresh_region_editor()
        self._refresh_page_regions()
        self._apply_detail_labels(updated)
        return True

    def _go_to_next_drafts(self) -> None:
        """Show the next page of the walk with open frames; if there is none, say so."""
        places = self._places_with_drafts()
        steps = len(self._extra_sequence)
        for cursor in ((self._extra_cursor + step) % steps for step in range(1, steps + 1)):
            student_index, page = self._extra_sequence[cursor]
            if (self._current_exam.students[student_index].pdf_filename, page) in places:
                self._go_to_extra_cursor(cursor)
                return
        self._status_var.set(f"{self._status_var.get()} · Keine weiteren Vorschläge")

    def _unconfirmed_on(self, places: set[tuple[str, int]] | None = None) -> StepPart | None:
        """The change "unconfirmed suggestions on ``places`` (``None`` = everywhere) are gone"; ``None`` if there are none."""
        drafts = [draft for draft in self._draft_regions.values() if draft.unconfirmed and (places is None or draft.place[:2] in places)]
        return StepPart.joined([self._draft_change(draft, None) for draft in drafts]) if drafts else None

    def _discard_suggestions(self) -> None:
        """"Vorschläge verwerfen": remove every unconfirmed one as one undo step; frames of the teacher's own stay."""
        self._remember_draft_text()
        part = self._unconfirmed_on()
        if part is None:
            return
        part.redo()
        self._controller.record_draft_step("Vorschläge verworfen", part)
        if self._selected_region_kind == "draft" and self._selected_region_id not in self._draft_regions:
            self._clear_region_selection()
        self._refresh_region_editor()
        self._refresh_page_regions()
        self._status_var.set("Vorschläge verworfen")
