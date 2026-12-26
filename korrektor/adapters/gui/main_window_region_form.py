from __future__ import annotations

from korrektor.adapters.gui.zuschnitt_drafts import OPEN_DRAFT_HINT
from korrektor.core.domain.task_regions import tasks_of_region


class MainWindowRegionFormMixin:
    """Select/save/delete the region chosen in the shared region tree (Superseiten and Einzelseiten).

    One commit path for both Zuschnitt steps: `_commit_reading_fields_if_possible`
    reads the task editor (shorthand, points optional for existing tasks)
    and calls `upsert_region_immediate` with the region's/draft's
    ``student_pdf`` ("" = Superseiten-Bereich, else Einzelseiten-Bereich).
    It runs on Enter, on leaving the field and via "Speichern". A draft with
    an empty editor is left alone without a message: it may stay open until
    "Zuschnitt abschließen", which lists every open draft
    (`MainWindowZuschnittDraftsMixin`).
    """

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
        rebuilt, keeping the position (`_on_extra_all_pages_switch`).
        """
        step = self._zuschnitt_step()
        if step is None:
            return
        if step == "extra":
            sequence = self._build_extra_sequence(self._current_exam)
            if sequence != self._extra_sequence:
                self._on_extra_all_pages_switch(bool(self._extra_all_pages_var.get()) or not sequence)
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
            self._show_task_specs_in_editor([(task.code, task.max_points, task.is_bonus) for task in tasks_of_region(self._current_exam, region)])
        self._sync_task_checklist_from_editor()
        self._refresh_page_regions()

    def _commit_reading_fields_if_possible(self) -> bool:
        """Persist the task editor's content for the selected region or draft (both Zuschnitt steps).

        Single commit path (Enter, <FocusOut>, "Speichern"); a draft becomes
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

        Returns:
            ``False`` only if the input was rejected (a message was shown),
            ``True`` if it was saved or there was nothing to save; Enter
            leaves the field only on ``True``.
        """
        return self._reading_commit_guard.run(self._commit_reading_fields_once)

    def _commit_reading_fields_once(self) -> bool:
        """One commit attempt of `_commit_reading_fields_if_possible` (same return contract, see there)."""
        if self._current_exam is None or self._selected_region_id is None or self._controller is None:
            return True
        self._remember_draft_text()  # a rejected input must stay with its draft
        task_specs = self._read_task_specs_from_editor()
        if task_specs is None:
            return False

        region = next((item for item in self._current_exam.regions if item.region_id == self._selected_region_id), None)
        draft = None if region is not None else self._draft_regions.get(self._selected_region_id)
        if region is None and draft is None:
            return True
        if draft is not None and not task_specs:
            self._status_var.set(OPEN_DRAFT_HINT)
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
        """Delete the selected draft or region, one undo step each (orphaned tasks/marks go with a region)."""
        if self._current_exam is None or self._selected_region_id is None:
            return
        if self._selected_region_id in self._draft_regions:
            self._change_draft(self._draft_regions[self._selected_region_id], None, "Offener Bereich gelöscht")
        elif self._controller is not None:
            self._current_exam = self._controller.delete_region_immediate(exam=self._current_exam, region_id=self._selected_region_id)
            self._apply_detail_labels(self._current_exam)
        else:
            return
        self._clear_region_selection()
        self._refresh_region_editor()
        self._refresh_page_regions()

    def _on_delete_region_key(self, _event: object) -> None:
        """Entf: Scan-Werkstatt page, correction mark, "ohne Bewertung" (Schritt 2 without selection) or region."""
        if self._active_view == "scan_workshop":
            if not self._is_editable_widget(self.root.focus_get()):
                self._scan_toggle_delete()
            return
        if self._active_view == "correction" and self._correction_mode_active:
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
