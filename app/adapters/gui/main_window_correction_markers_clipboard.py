from __future__ import annotations

import base64
from dataclasses import replace
from uuid import uuid4

from app.adapters.gui.dialog_services import messagebox
from app.core.domain.live_text import current_live_texts
from app.core.domain.mark_bounds import mark_bounds
from app.core.domain.models import PdfAnnotation
from app.infrastructure.rendering.mark_renderer import MarkStyle, render_mark

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.runtime import ui


class MainWindowCorrectionMarkersClipboardMixin:
    def _current_correction_annotations(self) -> list[PdfAnnotation]:
        """Marks of the current person that belong to one of the shown segments (see `_segment_for_annotation`)."""
        if self._current_exam is None:
            return []
        student = self._current_correction_student()
        if student is None or not self._correction_segments:
            return []
        return [
            item
            for item in self._current_exam.pdf_annotations
            if item.student_pdf == student.pdf_filename and self._segment_for_annotation(item) is not None
        ]

    def _selected_correction_annotation(self) -> PdfAnnotation | None:
        if self._correction_selected_annotation_id is None:
            return None
        annotation = self._annotation_by_id(self._correction_selected_annotation_id)
        if annotation is None:
            return None

        visible_ids = {item.annotation_id for item in self._current_correction_annotations()}
        if annotation.annotation_id not in visible_ids:
            return None
        return annotation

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

        self._annotation_clipboard = {
            "annotation_type": annotation.annotation_type,
            "content": annotation.content,
            "color_hex": self._normalize_marker_color_hex(annotation.color_hex),
            "font_size": self._normalize_marker_font_size(annotation.font_size),
            "rotation_deg": self._normalize_rotation_deg(annotation.rotation_deg),
            "mirrored": bool(annotation.mirrored),
            "live_value": annotation.live_value,
            "task_code": annotation.task_code,
            "rel_x": rel_x,
            "rel_y": rel_y,
        }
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
        if not self._annotation_clipboard:
            messagebox.showinfo("Hinweis", "Zwischenablage ist leer.")
            return False

        student = self._current_correction_student()
        segment = self._paste_target_segment()
        if student is None or segment is None:
            return False
        live_value = self._annotation_clipboard.get("live_value")
        if segment.holds_page_marks:
            box, region_id, task_code = segment.clip_box, "", ""
        else:
            template = self._correction_templates.get(segment.region_id)
            if template is None:
                return False
            if live_value is not None:
                messagebox.showinfo("Hinweis", "Eingefügte Werte (Punkte, Prozent, Note) gehören auf eine Seite – bitte in Schritt 2 „Ergebnisse“ einfügen.")
                return False
            box, region_id, task_code = template.box, template.region_id, self._selected_correction_task()[0] or ""

        rel_x = float(self._annotation_clipboard.get("rel_x", 0.5))
        rel_y = float(self._annotation_clipboard.get("rel_y", 0.5))
        x0, y0, x1, y1 = box
        annotation = PdfAnnotation(
            annotation_id=f"ann-{uuid4().hex[:12]}",
            student_pdf=student.pdf_filename,
            page_number=segment.page_number,
            annotation_type=str(self._annotation_clipboard.get("annotation_type", "symbol")),
            content=str(self._annotation_clipboard.get("content", "")).strip(),
            color_hex=self._normalize_marker_color_hex(self._annotation_clipboard.get("color_hex")),
            x=x0 + rel_x * (x1 - x0),
            y=y0 + rel_y * (y1 - y0),
            task_code=task_code,
            region_id=region_id,
            font_size=self._normalize_marker_font_size(self._annotation_clipboard.get("font_size", 14.0)),
            rotation_deg=self._normalize_rotation_deg(float(self._annotation_clipboard.get("rotation_deg", 0.0))),
            mirrored=bool(self._annotation_clipboard.get("mirrored", False)),
            live_value=live_value,
            sync_group_id="",
            position_detached=False,
            page_level=segment.holds_page_marks,
        )
        updated = self._controller.place_annotation_immediate(exam=self._current_exam, annotation=annotation)
        if updated is None:
            return False
        self._current_exam = updated
        self._correction_selected_annotation_id = annotation.annotation_id
        self._render_correction_annotations()
        self._status_var.set("Markierung eingefügt")
        return True

    def _paste_target_segment(self):
        """Segment a paste goes to: the one of the selected mark, else the first shown region or page."""
        selected = self._selected_correction_annotation()
        segment = self._segment_for_annotation(selected) if selected is not None else None
        return segment or next((item for item in self._correction_segments if item.region_id or item.holds_page_marks), None)

    def _annotation_by_id(self, annotation_id: str) -> PdfAnnotation | None:
        if self._current_exam is None:
            return None
        return next((item for item in self._current_exam.pdf_annotations if item.annotation_id == annotation_id), None)

    def _live_preview_texts(self, annotations: list[PdfAnnotation]) -> dict[str, str]:
        """Current texts of the shown Superposition marks (``{annotation_id: text}``), so the preview matches the export.

        Only reads the points file when a shown mark has a `LiveValue`; a mark
        whose value is missing now keeps its stored (last known) text, exactly
        like "Alle PDFs überschreiben". Nothing is changed or saved here.
        """
        if self._controller is None or self._current_exam is None or not any(item.live_value for item in annotations):
            return {}
        texts = current_live_texts(self._current_exam, self._controller.load_scores_for_exam(exam=self._current_exam))
        return {annotation_id: result.text for annotation_id, result in texts.items() if result.text is not None}

    def _render_correction_annotations(self) -> None:
        """Draw the person's marks of all shown segments, each converted through its own segment."""
        if self._correction_canvas is None:
            return
        self._correction_canvas.delete("correction_annotation")
        self._correction_annotation_items.clear()
        self._correction_annotation_photos.clear()
        annotations = self._current_correction_annotations()
        visible_ids = {item.annotation_id for item in annotations}
        if self._correction_selected_annotation_id not in visible_ids:
            self._correction_selected_annotation_id = None
        if not annotations:
            self._refresh_correction_sync_info()
            return

        live_texts = self._live_preview_texts(annotations)
        for annotation in annotations:
            segment = self._segment_for_annotation(annotation)
            canvas_pos = self._pdf_to_canvas_coords(annotation.x, annotation.y, segment)
            if canvas_pos is None:
                continue
            canvas_x, canvas_y = canvas_pos
            # Same pixels as the PDF stamp (mark_renderer); the image centre is the anchor point.
            shown = annotation
            if annotation.annotation_id in live_texts:
                shown = replace(annotation, content=live_texts[annotation.annotation_id])
            rendered = render_mark(MarkStyle.of(shown), segment.scale)
            photo = ui.PhotoImage(data=base64.b64encode(rendered.png).decode("ascii"), format="png")
            self._correction_annotation_photos.append(photo)
            item_id = self._correction_canvas.create_image(
                canvas_x,
                canvas_y,
                image=photo,
                anchor=ui.CENTER,
                tags=("correction_annotation", f"annotation:{annotation.annotation_id}"),
            )
            self._correction_annotation_items[annotation.annotation_id] = item_id
            if annotation.annotation_id == self._correction_selected_annotation_id:
                bbox = self._correction_canvas.bbox(item_id)
                if bbox is not None:
                    self._correction_canvas.create_rectangle(
                        bbox[0] - 4,
                        bbox[1] - 2,
                        bbox[2] + 4,
                        bbox[3] + 2,
                        outline="#f4a261",
                        width=2,
                        tags=("correction_annotation",),
                    )
                    self._correction_canvas.tag_raise(item_id)
        # Always (not only with a selection): the module "Auswahl" must also follow a deselection.
        self._refresh_correction_sync_info()
