from __future__ import annotations

from dataclasses import dataclass

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.core.domain.mark_bounds import mark_bounds
from korrektor.core.domain.mark_factory import clone_mark
from korrektor.core.domain.models import PdfAnnotation


@dataclass(frozen=True)
class CopiedMark:
    """The clipboard: a copy of the mark (later changes to the original do not reach it) and where it lay in its box (0 to 1)."""

    mark: PdfAnnotation
    rel_x: float
    rel_y: float


class MainWindowCorrectionMarkersClipboardMixin:
    """Copy, cut and paste marks (the program's own clipboard)."""

    def _copy_selected_correction_annotation(self) -> bool:
        """Copy the selected annotation's style/content to the local clipboard - pure UI state, no exam mutation.

        Deliberately does not touch `self._current_exam` or the undo
        history (Meilenstein 0.3): copying changes nothing about the exam,
        only `self._annotation_clipboard`.
        """
        annotation = self._selected_correction_annotation()
        if annotation is None:
            messagebox.showinfo("Hinweis", "Bitte zuerst eine Markierung auswählen.")
            return False

        segment = self._segment_for_annotation(annotation)
        clip_box = mark_bounds(annotation, self._correction_templates, segment.clip_box if segment is not None else None)
        if clip_box is None:
            messagebox.showinfo("Hinweis", "Die Markierung liegt außerhalb eines gültigen Bereichs.")
            return False

        width = max(1e-6, clip_box[2] - clip_box[0])
        height = max(1e-6, clip_box[3] - clip_box[1])
        rel_x = (annotation.x - clip_box[0]) / width
        rel_y = (annotation.y - clip_box[1]) / height

        self._annotation_clipboard = CopiedMark(clone_mark(annotation), rel_x, rel_y)
        self._status_var.set("Markierung kopiert")
        return True

    def _cut_selected_correction_annotation(self) -> bool:
        """Copy (clipboard-only) then delete the selection - the deletion is the one Exam-mutating step.

        Copying itself never becomes a `HistoryAction` (see
        `_copy_selected_correction_annotation`); only the delete that
        follows (`MainWindowCorrectionMarkersTransformMixin._delete_selected_correction_annotation`)
        persists and pushes one.
        """
        if not self._copy_selected_correction_annotation():
            return False
        return self._delete_selected_correction_annotation()

    def _paste_correction_annotation(self) -> bool:
        """Paste the clipboard annotation into the target segment and persist immediately.

        Into a region segment (Schritt 1) it becomes a mark of that region and the
        current task; into the page segment of Schritt 2 (``holds_page_marks``) a
        Seitenmarke. An inserted value (``live_value``) only goes onto a page:
        values live in Schritt 2 alone (`mark_bounds`), so pasting one into a
        region is refused with a hint instead of creating a region-bound value.
        """
        if self._current_exam is None or self._controller is None:
            return False
        copied = self._annotation_clipboard
        if copied is None:
            messagebox.showinfo("Hinweis", "Zwischenablage ist leer.")
            return False

        student = self._current_correction_student()
        segment = self._paste_target_segment()
        if student is None or segment is None:
            return False
        if segment.holds_page_marks:
            box, region_id, task_code = segment.clip_box, "", ""
        else:
            template = self._correction_templates.get(segment.region_id)
            if template is None:
                return False
            if copied.mark.live_value is not None:
                messagebox.showinfo("Hinweis", "Eingefügte Werte (Punkte, Prozent, Note) gehören auf eine Seite – bitte in Schritt 2 „Ergebnisse“ einfügen.")
                return False
            box, region_id, task_code = template.box, template.region_id, self._selected_correction_task()[0] or ""

        x0, y0, x1, y1 = box
        annotation = clone_mark(
            copied.mark,
            student_pdf=student.pdf_filename,
            page_number=segment.page_number,
            x=x0 + copied.rel_x * (x1 - x0),
            y=y0 + copied.rel_y * (y1 - y0),
            task_code=task_code,
            region_id=region_id,
            page_level=segment.holds_page_marks,
        )
        updated = self._controller.place_annotation_immediate(exam=self._current_exam, annotation=annotation)
        if updated is None:
            return False
        self._current_exam = updated
        self._mark_selection.select(annotation.annotation_id)
        self._render_correction_annotations()
        self._status_var.set("Markierung eingefügt")
        return True

    def _paste_target_segment(self):
        """Segment a paste goes to: the one of the selected mark, else the first shown region or page."""
        selected = self._selected_correction_annotation()
        segment = self._segment_for_annotation(selected) if selected is not None else None
        return segment or next((item for item in self._correction_segments if item.region_id or item.holds_page_marks), None)
