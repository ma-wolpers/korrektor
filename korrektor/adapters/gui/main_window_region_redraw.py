from __future__ import annotations

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.main_window_types import DraftPlace, DraftRegion
from korrektor.core.domain.region_edit import region_placement_error


class MainWindowRegionRedrawMixin:
    """Give a region or draft another place: "Bereich neu ziehen" (next drawn box) and moving it with the mouse.

    Both go through `_place_region` and work the same for Superseiten- and
    Einzelseiten-Bereiche (schema v2: both are regions). Either way it is one
    undo step: a saved region is changed through `upsert_region_immediate`, a
    draft, which lives only in the window, through `_change_draft`.
    """

    def _arm_redraw_selected_region(self) -> None:
        """Arm "Bereich neu ziehen" for the selected saved region or draft (Superseiten or Einzelseiten)."""
        if self._selected_region_id is None:
            messagebox.showinfo("Hinweis", "Bitte zuerst einen Bereich in der Liste oder auf der Seite auswählen.")
            return
        self._redraw_target_region_id = self._selected_region_id
        self._status_var.set("Neuziehen aktiv: Die nächste gezogene Box überschreibt den ausgewählten Bereich.")

    def _clear_pending_redraw(self) -> None:
        """Disarm „Bereich neu ziehen“."""
        self._redraw_target_region_id = None

    def _place_of(self, item_id: str) -> DraftPlace | None:
        """Where the region or draft ``item_id`` lies, ``None`` if it no longer exists."""
        draft = self._draft_regions.get(item_id)
        if draft is not None:
            return draft.place
        region = next((item for item in self._current_exam.regions if item.region_id == item_id), None)
        if region is None:
            return None
        return region.student_pdf, region.page_number, (region.box.x0, region.box.y0, region.box.x1, region.box.y1)

    def _try_apply_pending_redraw(self, *, student_pdf: str, page_number: int, box: tuple[float, float, float, float]) -> bool:
        """Apply an armed redraw with the drawn ``box``; ``True`` if the box was consumed (also when it was refused).

        A target deleted meanwhile frees the box for a new draft (``False``).
        """
        target = self._redraw_target_region_id
        self._clear_pending_redraw()
        if target is None or self._place_of(target) is None:
            return False
        self._place_region(target, student_pdf=student_pdf, page_number=page_number, box=box, action="neu gezogen")
        return True

    def _place_region(
        self, item_id: str, *, student_pdf: str, page_number: int, box: tuple[float, float, float, float], action: str
    ) -> bool:
        """Put a region or draft at ``box``; ``False`` if that was refused, declined or the task field was rejected.

        It keeps its id, label, tasks and kind (Superseiten stays
        Superseiten); ``student_pdf`` is the page's PDF and used for
        Einzelseiten only. What is typed in the task field is saved first,
        because selecting the frame again shows its saved tasks; only the
        selected draft itself keeps its text anyway. Placing runs in the task
        field's `CommitGuard`: a question takes the focus from the field, whose
        ``<FocusOut>`` would otherwise save the exam a second time meanwhile.

        Args:
            action: Names the step ("Bereich verschoben: B").
        """
        moves_selected_draft = item_id == self._selected_region_id and item_id in self._draft_regions
        if not moves_selected_draft and not self._commit_reading_fields_if_possible():
            return False
        if not self._reading_commit_guard.run(lambda: self._place_region_once(item_id, student_pdf, page_number, box, action)):
            return False
        self._refresh_region_editor()
        self._select_region_by_id(item_id)
        return True

    def _place_region_once(self, item_id: str, student_pdf: str, page_number: int, box: tuple[float, float, float, float], action: str) -> bool:
        """The change itself (`_place_region`): the draft in the window or the region in the exam file."""
        draft = self._draft_regions.get(item_id)
        if draft is not None:
            return self._place_draft(draft, (student_pdf if draft.student_pdf else "", page_number, box), action)
        region = next((item for item in self._current_exam.regions if item.region_id == item_id), None)
        if region is None:
            return False
        updated = self._controller.upsert_region_immediate(
            exam=self._current_exam,
            student_pdf=student_pdf if region.student_pdf else "",
            page_number=page_number,
            box=box,
            task_specs=[(code, None) for code in region.task_codes],
            area_codes=region.assigned_area_codes,
            region_id=region.region_id,
            action=action,
        )
        if updated is None:
            return False
        self._current_exam = updated
        self._apply_detail_labels(updated)
        return True

    def _place_draft(self, draft: DraftRegion, place: DraftPlace, action: str) -> bool:
        """Put a draft at ``place`` unless it may not lie there (rule A4, `region_placement_error`, as for saving)."""
        problem = region_placement_error(self._current_exam, place[0], place[1])
        if problem:
            messagebox.showerror("Bereich nicht möglich", problem)
            return False
        self._change_draft(draft, place, f"Bereich {action}")
        return True
