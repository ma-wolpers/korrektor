from __future__ import annotations

from dataclasses import dataclass

from korrektor.adapters.gui.dialog_services import messagebox
from korrektor.adapters.gui.main_window_types import CorrectionSegment
from korrektor.core.domain.mark_bounds import mark_bounds
from korrektor.core.domain.mark_factory import clone_mark
from korrektor.core.domain.mark_labels import counted_marks
from korrektor.core.domain.models import PdfAnnotation


@dataclass(frozen=True)
class CopiedMark:
    """One mark in the clipboard: a copy (later changes to the original do not reach it) and where it lay in its box (0 to 1)."""

    mark: PdfAnnotation
    rel_x: float
    rel_y: float


class MainWindowCorrectionMarkersClipboardMixin:
    """Copy, cut and paste marks (the program's own clipboard)."""

    def _copy_selected_correction_annotation(self) -> bool:
        """Copy the selected marks to the local clipboard - pure UI state, no exam mutation.

        Deliberately does not touch `self._current_exam` or the undo
        history (Meilenstein 0.3): copying changes nothing about the exam,
        only `self._annotation_clipboard`.
        """
        copied: list[CopiedMark] = []
        for mark in self._marks_to_change():
            segment = self._segment_for_annotation(mark)
            clip_box = mark_bounds(mark, self._correction_templates, segment.clip_box if segment is not None else None)
            if clip_box is None:
                messagebox.showinfo("Hinweis", "Die Markierung liegt außerhalb eines gültigen Bereichs.")
                return False
            width = max(1e-6, clip_box[2] - clip_box[0])
            height = max(1e-6, clip_box[3] - clip_box[1])
            copied.append(CopiedMark(clone_mark(mark), (mark.x - clip_box[0]) / width, (mark.y - clip_box[1]) / height))
        if not copied:
            return False
        self._annotation_clipboard = tuple(copied)
        self._status_var.set(f"{counted_marks(len(copied))} kopiert")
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

    def _paste_correction_annotation(self, into: CorrectionSegment | None = None) -> bool:
        """Paste the marks of the clipboard into the target segment and persist them as one undo step.

        ``into`` is the Bereich or page to paste into (right click); without one, or if it
        takes no marks, `_paste_target_segment` chooses.

        Into a region segment (Schritt 1) they become marks of that region and the
        current task; into the page segment of Schritt 2 (``holds_page_marks``)
        Seitenmarken. Marks copied from several regions go back into those that are
        shown. An inserted value (``live_value``) only goes onto a page:
        values live in Schritt 2 alone (`mark_bounds`), so pasting one into a
        region is refused with a hint instead of creating a region-bound value.
        """
        if self._current_exam is None or self._controller is None:
            return False
        copied = self._annotation_clipboard
        if not copied:
            messagebox.showinfo("Hinweis", "Zwischenablage ist leer.")
            return False
        student, target = self._current_correction_student(), self._paste_target_segment(into)
        if student is None or target is None:
            return False

        shown = {segment.region_id: segment for segment in self._correction_segments}
        from_several = len({item.mark.region_id for item in copied}) > 1
        pasted = []
        for item in copied:
            segment = shown.get(item.mark.region_id, target) if from_several else target
            if item.mark.live_value is not None and not segment.holds_page_marks:
                messagebox.showinfo("Hinweis", "Eingefügte Werte (Punkte, Prozent, Note) gehören auf eine Seite – bitte in Schritt 2 „Ergebnisse“ einfügen.")
                return False
            mark = self._pasted_mark(item, segment, student.pdf_filename)
            if mark is None:
                return False
            pasted.append(mark)
        return self._add_marks(pasted, f"{counted_marks(len(pasted))} eingefügt")

    def _pasted_mark(self, copied: CopiedMark, segment: CorrectionSegment, student_pdf: str) -> PdfAnnotation | None:
        """The copied mark at the same relative place of ``segment``; ``None`` if its region is unknown."""
        if segment.holds_page_marks:
            box, region_id, task_code = segment.clip_box, "", ""
        else:
            template = self._correction_templates.get(segment.region_id)
            if template is None:
                return None
            box, region_id, task_code = template.box, template.region_id, self._selected_correction_task()[0] or ""
        x0, y0, x1, y1 = box
        return clone_mark(
            copied.mark,
            student_pdf=student_pdf,
            page_number=segment.page_number,
            x=x0 + copied.rel_x * (x1 - x0),
            y=y0 + copied.rel_y * (y1 - y0),
            task_code=task_code,
            region_id=region_id,
            page_level=segment.holds_page_marks,
        )

    def _paste_target_segment(self, wished: CorrectionSegment | None) -> CorrectionSegment | None:
        """Segment a paste goes to: the wished one, else that of the (first) selected mark, else the first shown region or page."""
        if wished is not None and (wished.region_id or wished.holds_page_marks):
            return wished
        selected = self._selected_correction_annotations()
        segment = self._segment_for_annotation(selected[0]) if selected else None
        return segment or next((item for item in self._correction_segments if item.region_id or item.holds_page_marks), None)
