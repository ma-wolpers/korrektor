from __future__ import annotations

from korrektor.adapters.gui.zuschnitt_drafts import MISSING_NUMBER_HINT, OPEN_DRAFT_HINT, one_line_tasks
from korrektor.core.domain.task_regions import tasks_of_region
from korrektor.core.domain.task_spec import format_task_specs


class MainWindowRegionFormMixin:
    """Select/save/delete the region chosen in the shared region tree (Superseiten and Einzelseiten).

    One commit path for both Zuschnitt steps: `_commit_reading_fields_if_possible`
    reads the task editor (shorthand, points optional for existing tasks)
    and calls `upsert_region_immediate` with the region's/draft's
    ``student_pdf`` ("" = Superseiten-Bereich, else Einzelseiten-Bereich).
    It runs on Enter, on leaving the field, on a tick in the checklist, and
    before anything moves on from the selected region without taking the
    focus from the field: another frame clicked or drawn, page, Abgabe or
    step changed, Zuschnitt left. That is why there is no "Speichern" button.
    A draft with an empty editor or a bare letter ("C", task number missing)
    is left alone without a message: it may stay open until
    "Zuschnitt abschließen", which lists every open draft
    (`MainWindowZuschnittDraftsMixin`). An unconfirmed suggestion is only
    saved with ``confirm=True`` (Enter, tick), see `zuschnitt_suggestions`.
    """

    def _specs_of_region(self, region) -> list[tuple[str, float, bool]]:
        """Tasks of a saved region as ``(code, points, bonus)``, the form `format_task_specs` writes."""
        return [(task.code, task.max_points, task.is_bonus) for task in tasks_of_region(self._current_exam, region)]

    def _clear_region_selection(self) -> None:
        """Nothing selected any more: forget the selection and empty the task editor (list and page are the caller's job)."""
        self._selected_region_id = None
        self._selected_region_kind = None
        self._active_region_var.set("-")
        self._show_task_specs_in_editor([])

    def _refresh_zuschnitt_after_reload(self) -> None:
        """Bring the shown Zuschnitt step up to date after the exam was reloaded in place (undo/redo).

        Called after `_refresh_region_editor` rebuilt the list. The selected
        region or draft is selected again if it still exists, so the task
        editor shows its restored tasks; without that the next commit on
        leaving the field would write the old text back and undo the undo.
        Otherwise the selection is cleared. In Schritt 2 an undone
        Superseiten-Bereich changes which pages are walked: then the walk is
        rebuilt, keeping the position (`_show_extra_walk`).
        """
        step = self._zuschnitt_step()
        if step is None:
            return
        if step == "extra":
            sequence = self._build_extra_sequence(self._current_exam)
            if sequence != self._extra_sequence:
                self._show_extra_walk(bool(self._extra_all_pages_var.get()) or not sequence)
                return
        if any(region_id == self._selected_region_id for _kind, region_id in self._region_tree_rows.values()):
            self._select_region_by_id(self._selected_region_id)
        else:
            self._clear_region_selection()
        self._rerender_active_page()

    def _on_region_selected(self, _event: object) -> None:
        """Show the selected region's/draft's tasks in the editor and highlight it on the page."""
        if self._current_exam is None:
            return
        selection = self._regions_tree.selection()
        if not selection:
            self._selected_region_id = None
            self._selected_region_kind = None
            self._active_region_var.set("-")
            self._sync_task_checklist_from_editor()
            return

        row_value = self._region_tree_rows.get(selection[0])
        if row_value is None:
            return
        kind, region_id = row_value
        self._selected_region_kind = kind

        if kind == "draft":
            draft = self._draft_regions.get(region_id)
            if draft is None:
                return
            self._selected_region_id = draft.draft_id
            area = draft.area_codes[0] if draft.area_codes else "-"
            self._active_region_var.set(f"{area} (Draft)")
            self._show_task_text_in_editor(draft.typed_text)
        else:
            region = next((item for item in self._current_exam.regions if item.region_id == region_id), None)
            if region is None:
                return
            self._selected_region_id = region_id
            self._active_region_var.set(region.assigned_area_codes[0] if region.assigned_area_codes else "-")
            self._show_task_specs_in_editor(self._specs_of_region(region))
        self._sync_task_checklist_from_editor()
        self._refresh_page_regions()

    def _commit_reading_fields_if_possible(self, *, confirm: bool = False) -> bool:
        """Persist the task editor's content for the selected region or draft (both Zuschnitt steps).

        Single commit path (all triggers: see the class); a draft becomes
        a region on success and stays a draft on any rejection. A draft with
        an empty editor is not committed at all - no dialog, only a status
        hint - because leaving the field right after drawing (to draw the
        next box, turn the page, press Escape) is normal; "Zuschnitt
        abschließen" is where open drafts are reported. A saved region with
        an emptied editor is still rejected by `upsert_region_immediate`
        (a region needs a task; removing it is "Löschen").

        Not re-entrant (`CommitGuard`): a rejection shows a modal dialog whose
        focus change would otherwise call this method again via <FocusOut>
        and stack the same error.

        Args:
            confirm: The user means this very frame, so an unconfirmed suggestion is saved, too.

        Returns:
            ``False`` only if the input was rejected (a message was shown),
            ``True`` if it was saved or there was nothing to save; Enter
            leaves the field only on ``True``.
        """
        return self._reading_commit_guard.run(lambda: self._commit_reading_fields_once(confirm))

    def _commit_reading_fields_once(self, confirm: bool) -> bool:
        """One commit attempt of `_commit_reading_fields_if_possible` (same return contract, see there).

        An untouched field of a saved region is done at once, without looking
        at any file: this also runs on every page turn.
        """
        if self._current_exam is None or self._selected_region_id is None or self._controller is None:
            return True
        region = next((item for item in self._current_exam.regions if item.region_id == self._selected_region_id), None)
        if region is not None and one_line_tasks(self._task_editor_text()) == format_task_specs(self._specs_of_region(region)):
            return True
        self._remember_draft_text()  # a rejected input must stay with its draft
        draft = None if region is not None else self._draft_regions.get(self._selected_region_id)
        if draft is not None and draft.unconfirmed and not confirm:
            return True
        task_specs = self._read_task_specs_from_editor()
        if task_specs is None:
            return False
        if region is None and draft is None:
            return True
        if draft is not None and not task_specs:
            self._status_var.set(OPEN_DRAFT_HINT)
            return True
        if draft is not None and (open_codes := self._codes_without_number(task_specs)):
            self._status_var.set(MISSING_NUMBER_HINT.format(codes=", ".join(open_codes), first=open_codes[0]))
            return True
        student_pdf, page_number, box = self._place_of(self._selected_region_id)
        labels, region_id = (region.assigned_area_codes, region.region_id) if region is not None else (draft.area_codes, None)
        draft_becomes_region = None if draft is None else self._draft_change(draft, None)
        before_ids = {item.region_id for item in self._current_exam.regions}
        updated = self._controller.upsert_region_immediate(
            exam=self._current_exam,
            student_pdf=student_pdf,
            page_number=page_number,
            box=box,
            task_specs=task_specs,
            area_codes=labels,
            region_id=region_id,
            beside=draft_becomes_region,
        )
        if updated is None:
            return False
        persisted_id = region_id or next((item.region_id for item in reversed(updated.regions) if item.region_id not in before_ids), None)
        # A row just clicked in the list is already selected there, while the field still belongs to
        # the old one: go on with that row, the rebuild below would otherwise lose the click.
        picked = {self._region_tree_rows[row][1] for row in self._regions_tree.selection()} - {self._selected_region_id}
        if draft_becomes_region is not None:
            draft_becomes_region.redo()
            if self._redraw_target_region_id == draft.draft_id:
                self._redraw_target_region_id = persisted_id
        self._current_exam = updated
        self._refresh_region_editor()
        selected_id = next(iter(picked), persisted_id)
        if selected_id:
            self._select_region_by_id(selected_id)
        self._apply_detail_labels(updated)
        return True

    def _delete_selected_region(self) -> None:
        """Delete the selected draft or region, one undo step each (orphaned tasks/marks go with a region).

        Runs in the task field's `CommitGuard`: the question about removed
        marks takes the focus from the field, whose ``<FocusOut>`` would
        otherwise save the region that is just being deleted. Afterwards the
        cursor leaves the field like after Enter, so the arrow keys turn pages
        again. On "Nein" the region stays selected.
        """
        if self._current_exam is None or self._selected_region_id is None or self._controller is None:
            return
        if self._reading_commit_guard.run(self._delete_selected_region_once):
            self._leave_unused_task_field()

    def _delete_selected_region_once(self) -> bool:
        """The deletion itself; ``False`` if it was declined or failed (nothing changed)."""
        draft = self._draft_regions.get(self._selected_region_id)
        if draft is not None:
            self._change_draft(draft, None, "Offener Bereich gelöscht")
        else:
            updated = self._controller.delete_region_immediate(exam=self._current_exam, region_id=self._selected_region_id)
            if updated is self._current_exam:
                return False
            self._current_exam = updated
            self._apply_detail_labels(updated)
        self._clear_region_selection()
        self._refresh_region_editor()
        self._refresh_page_regions()
        return True

    def _task_field_has_focus(self) -> bool:
        """Whether the cursor is in the task editor (either mode)."""
        return self.root.focus_get() in (self._quick_tasks_entry, self._form_tasks_text)

    def _leave_unused_task_field(self) -> None:
        """Take the cursor out of the task field if no region is selected any more (typing there would go nowhere)."""
        if self._selected_region_id is None and self._task_field_has_focus():
            self.root.focus_set()

    def _save_typed_tasks_before_history_step(self) -> bool:
        """Strg+Z/Strg+Y in the Zuschnitt: save changed text of a saved region first, so that this input is what gets undone.

        A draft is not saved: its text stays with it anyway, and saving would
        be undone by the same key, then saved again by the next one, for ever.
        ``False`` = the input was rejected (message shown), nothing is undone.
        """
        return self._selected_region_id in self._draft_regions or self._commit_reading_fields_if_possible()

    def _on_delete_region_key(self, _event: object) -> None:
        """Entf: Scan-Werkstatt page, correction mark, "ohne Bewertung" (Schritt 2 without selection) or region."""
        if self._active_view == "scan_workshop":
            if not self._is_editable_widget(self.root.focus_get()):
                self._scan_toggle_delete()
            return
        if self._active_view == "correction" and self._correction_mode_active:
            if not self._types_free_text():
                self._delete_selected_correction_annotation()
            return
        if self._is_editable_widget(self.root.focus_get()):
            return
        if self._active_view == "reading" and self._detail_submode == "extra" and self._extra_mode_active and self._selected_region_id is None:
            # Zuschnitt Schritt 2: Entf toggles "ohne Bewertung" for the current page;
            # with a region selected in the list it deletes that region.
            self._toggle_current_page_unscored()
            return
        self._delete_selected_region()
