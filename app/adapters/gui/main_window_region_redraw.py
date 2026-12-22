from __future__ import annotations

from app.adapters.gui.dialog_services import messagebox
from app.core.domain.region_edit import region_placement_error

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.runtime import treeview_selection


class MainWindowRegionRedrawMixin:
    """"Bereich neu ziehen": arm a redraw for the selected region or draft and apply it on the next drawn box.

    Works the same for Superseiten- and Einzelseiten-Bereiche (schema v2: both
    are regions). A saved region is changed through `upsert_region_immediate`
    (one undo step); a draft lives only in the window (`_draft_regions`), so it
    just takes the new box - no saving, no undo step.
    """

    def _arm_redraw_selected_region(self) -> None:
        """Arm "Bereich neu ziehen" for the selected saved region or draft (Superseiten or Einzelseiten)."""
        if self._selected_region_id is None or self._selected_region_kind not in {"region", "draft"}:
            messagebox.showinfo("Hinweis", "Bitte zuerst einen Bereich in der Liste oder auf der Seite auswählen.")
            return
        self._redraw_target_region_kind = self._selected_region_kind
        self._redraw_target_region_id = self._selected_region_id
        self._redraw_on_next_box = True
        self._status_var.set("Neuziehen aktiv: Die nächste gezogene Box überschreibt den ausgewählten Bereich.")

    def _clear_pending_redraw(self) -> None:
        """Disarm „Bereich neu ziehen“."""
        self._redraw_target_region_kind = None
        self._redraw_target_region_id = None
        self._redraw_on_next_box = False

    def _try_apply_pending_redraw(
        self,
        *,
        student_pdf: str,
        page_number: int,
        box: tuple[float, float, float, float],
    ) -> bool:
        """Apply an armed redraw with the drawn ``box``; ``True`` if the box was consumed.

        The region or draft keeps its id, label, tasks and kind (Superseiten
        stays Superseiten); only page and box change. ``student_pdf`` is the
        page the box was drawn on and is used for Einzelseiten only.
        """
        if not self._redraw_on_next_box or self._redraw_target_region_id is None:
            return False
        if self._controller is None or self._current_exam is None:
            self._clear_pending_redraw()
            return False
        if self._redraw_target_region_kind == "draft":
            return self._apply_draft_redraw(student_pdf=student_pdf, page_number=page_number, box=box)
        region = next((item for item in self._current_exam.regions if item.region_id == self._redraw_target_region_id), None)
        if region is None:
            self._clear_pending_redraw()
            messagebox.showerror("Bereich fehlt", "Der ausgewählte Bereich konnte nicht mehr gefunden werden.")
            return False
        updated = self._controller.upsert_region_immediate(
            exam=self._current_exam,
            student_pdf=student_pdf if region.student_pdf else "",
            page_number=page_number,
            box=box,
            task_specs=[(code, None) for code in region.task_codes],
            area_codes=region.assigned_area_codes,
            region_id=region.region_id,
        )
        self._clear_pending_redraw()
        if updated is None:
            return True
        self._current_exam = updated
        self._refresh_region_editor()
        self._select_region_by_id(region.region_id)
        self._apply_detail_labels(updated)
        area_text = region.assigned_area_codes[0] if region.assigned_area_codes else region.region_id
        self._status_var.set(f"Bereich {area_text} neu gezogen und überschrieben.")
        return True

    def _apply_draft_redraw(self, *, student_pdf: str, page_number: int, box: tuple[float, float, float, float]) -> bool:
        """Move the armed draft to the drawn ``box`` on ``page_number``; ``True`` if the box was consumed.

        An Einzelseiten draft follows the page it was drawn on (``student_pdf``),
        a Superseiten draft stays one; a page it may not lie on (rule A4,
        `region_placement_error`, as for saving) is refused with the reason and
        the draft stays where it was. The editor text is kept: the list row is
        selected again without the selection event, which would load the
        draft's (empty) ``task_specs`` and drop what was typed. A draft deleted
        meanwhile frees the box for a new draft (``False``).
        """
        draft = self._draft_regions.get(self._redraw_target_region_id)
        self._clear_pending_redraw()
        if draft is None or self._current_exam is None:
            return False
        target_pdf = student_pdf if draft.student_pdf else ""
        problem = region_placement_error(self._current_exam, target_pdf, page_number)
        if problem:
            messagebox.showerror("Bereich nicht möglich", problem)
            return True
        draft.box, draft.page_number, draft.student_pdf = box, page_number, target_pdf
        self._refresh_region_editor()
        row_id = next((row for row, (_kind, item_id) in self._region_tree_rows.items() if item_id == draft.draft_id), None)
        if row_id is not None:
            treeview_selection.set(self._regions_tree, [row_id], notify=False)
        label = draft.area_codes[0] if draft.area_codes else "ohne Namen"
        self._status_var.set(f"Bereich {label} neu gezogen.")
        return True
