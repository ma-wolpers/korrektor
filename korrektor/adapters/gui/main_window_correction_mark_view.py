"""Showing the current person's marks on the correction canvas."""

from __future__ import annotations

from dataclasses import replace

import fitz
from PIL import Image

from korrektor.adapters.gui.main_window_types import CorrectionSegment
from korrektor.adapters.gui.pixmap_photo import photo_from_pixmap
from korrektor.core.domain.live_text import current_live_texts
from korrektor.core.domain.mark_order import bottom_to_top
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle

from bw_gui.runtime import ui
from bw_gui.theming import canvas_text_fill

NOTE_TAG = "correction_note"
"""Canvas tag of the grey texts on the correction canvas (headers of the crops, "kein Bereich")."""


class MainWindowCorrectionMarkViewMixin:
    """What of the exam's marks is on the canvas.

    `_render_correction_annotations` shows everything anew and is called after every change of
    the exam. While a mark is dragged, `_redraw_marks` updates only the marks that changed.
    The images are owned by the `MarkLayer` ``_mark_layer``, the chosen marks by the
    `MarkSelection` ``_mark_selection``; the frame with the grips around the selected one is
    `MainWindowCorrectionMarkGripsMixin`.
    """

    def _clear_correction_canvas(self) -> None:
        """Take everything off the correction canvas: page images, segments, marks and frame.

        The only place that empties this canvas, so nothing of the old view can be hit or left behind.
        A text being typed is finished first (deleting the canvas items would leave its field behind),
        and the toolbox closes: its place would lie in another work or at another spot from now on.
        """
        self._tool_bar.close_drawer()
        self._leave_mark_text()
        self._correction_drawn_width = self._correction_canvas.winfo_width()
        self._correction_segments = []
        self._correction_heading_ends = {}
        self._correction_photos = []
        self._mark_layer.clear()
        self._mark_layer.pages.clear()
        self._mark_frame.hide()
        self._correction_canvas.delete("all")

    def _show_page_image(self, pixmap: fitz.Pixmap, top: float = 0.0) -> None:
        """Lay a rendered page or crop on the canvas at the left edge; highlighters blend with it (`MarkLayer.pages`)."""
        image = Image.frombytes("L" if pixmap.n == 1 else "RGB", (pixmap.width, pixmap.height), pixmap.samples)
        photo = photo_from_pixmap(self.tk_root, pixmap)
        self._correction_photos.append(photo)
        self._correction_canvas.create_image(0, top, anchor=ui.NW, image=photo)
        self._mark_layer.pages.add(image, 0, round(top))

    def _color_correction_notes(self) -> None:
        """Give the grey texts on the canvas the theme's colour (when drawn and after a theme switch)."""
        for item in self._correction_canvas.find_withtag(NOTE_TAG):
            canvas_text_fill(self._correction_canvas, item, token="fg_muted")

    def _annotation_by_id(self, annotation_id: str) -> PdfAnnotation | None:
        """The mark with this id in the open exam."""
        if self._current_exam is None:
            return None
        return next((item for item in self._current_exam.pdf_annotations if item.annotation_id == annotation_id), None)

    def _current_correction_annotations(self) -> list[PdfAnnotation]:
        """Marks of the current person that belong to one of the shown segments (see `_segment_for_annotation`), bottom to top."""
        if self._current_exam is None:
            return []
        student = self._current_correction_student()
        if student is None or not self._correction_segments:
            return []
        return bottom_to_top(
            item
            for item in self._current_exam.pdf_annotations
            if item.student_pdf == student.pdf_filename and self._segment_for_annotation(item) is not None
        )

    def _selected_correction_annotation(self) -> PdfAnnotation | None:
        """The one selected mark, if it is shown; ``None`` also if several are selected."""
        marks = self._selected_correction_annotations()
        return marks[0] if len(marks) == 1 else None

    def _live_preview_texts(self, annotations: list[PdfAnnotation]) -> dict[str, str]:
        """Current texts of the shown Superposition marks (``{annotation_id: text}``), so the preview matches the export.

        Only reads the points file when a shown mark has a `LiveValue`; a mark
        whose value is missing now keeps its stored (last known) text, exactly
        like the PDF write-back. Nothing is changed or saved here.
        """
        if self._controller is None or self._current_exam is None or not any(item.live_value for item in annotations):
            return {}
        texts = current_live_texts(self._current_exam, self._controller.load_scores_for_exam(exam=self._current_exam))
        return {annotation_id: result.text for annotation_id, result in texts.items() if result.text is not None}

    def _render_correction_annotations(self) -> None:
        """Show the person's marks of all segments anew, with the frame around the selected one."""
        annotations = self._current_correction_annotations()
        self._mark_selection.retain({item.annotation_id for item in annotations})
        self._mark_layer.clear()
        self._correction_live_texts = self._live_preview_texts(annotations)
        for annotation in annotations:
            self._show_mark(annotation, self._segment_for_annotation(annotation))
        self._mark_layer.raise_marks(self._mark_selection.ids)
        self._show_mark_frame()
        # Always (not only with a selection): the module "Auswahl" must also follow a deselection.
        self._refresh_correction_sync_info()
        self._refresh_ready_texts()
        self._show_correction_origin()

    def _redraw_marks(self, annotations: list[PdfAnnotation]) -> None:
        """Show changed marks as they are now (a running gesture); marks that are not on the canvas are left out."""
        for annotation in annotations:
            segment = self._segment_for_annotation(annotation)
            if annotation.annotation_id in self._mark_layer and segment is not None:
                self._show_mark(annotation, segment)
        self._show_mark_frame()

    def _show_mark(self, annotation: PdfAnnotation, segment: CorrectionSegment) -> None:
        """Draw or move one mark, converted through its own segment; the image centre is its anchor point.

        A text that is being changed is not drawn, its field stands there.
        """
        if annotation.annotation_id == self._mark_text_editor.target:
            return
        shown = annotation
        if annotation.annotation_id in self._correction_live_texts:
            shown = replace(annotation, content=self._correction_live_texts[annotation.annotation_id])
        centre = self._pdf_to_canvas_coords(annotation.x, annotation.y, segment)
        if centre is not None:
            self._mark_layer.show(annotation.annotation_id, MarkStyle.of(shown), centre, segment.scale)
