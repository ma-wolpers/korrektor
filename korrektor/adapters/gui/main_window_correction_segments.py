from __future__ import annotations

from pathlib import Path

import fitz

from korrektor.adapters.gui.main_window_correction_mark_view import NOTE_TAG
from korrektor.adapters.gui.main_window_types import CorrectionSegment, CorrectionTemplate
from korrektor.core.domain.annotation_move import MoveTarget
from korrektor.core.domain.mark_bounds import point_in_box
from korrektor.core.domain.models import ExamProject, PdfAnnotation, TaskDefinition
from korrektor.core.domain.task_regions import missing_task_pages, regions_for_task, tasks_of_region
from korrektor.infrastructure.pdf.student_page import student_page

from bw_gui.runtime import ui

_HEADER_HEIGHT = 20.0
_LABEL_HEADER_HEIGHT = 30.0
"""Heading of a Bereich on a page from a Nachscan: room for the label "● neu" (`main_window_correction_origin`)."""
_GAP = 12.0


class MainWindowCorrectionSegmentsMixin:
    """Task-centric correction view: every region of the current (sub)task, stacked as segments.

    For the current person and task, `regions_for_task` yields the
    Superseiten-Bereiche plus that person's Einzelseiten-Bereiche (by page
    and top edge); each is rendered as a crop with a small header
    ("Seite 2" / "Seite 5 · Einzelseite") into one scrollable canvas.
    Coordinates are always converted through exactly one segment:
    `_segment_at` (a click), `_segment_for_annotation` (drawing a mark), or
    the remembered drag segment (a drag moves the mark into the region under
    the cursor, see `_drag_target_segment`).
    The full-page Supersymbol preview and the page of Korrektur-Schritt 2
    install a single segment the same way (`_install_single_segment`);
    `_render_correction_preview` hands Schritt 2 to `_render_results_page`.
    """

    # --- templates (all regions, keyed by region_id) ---------------------------------

    @staticmethod
    def _build_correction_templates(exam: ExamProject) -> dict[str, CorrectionTemplate]:
        """One `CorrectionTemplate` per region (Superseiten and Einzelseiten), keyed by ``region_id``.

        Used to resolve a mark's region box (copy, PDF writeback). Assumes
        ``exam`` passed `validate_regions` (unique ids and labels).
        """
        return {
            region.region_id: CorrectionTemplate(
                region_id=region.region_id,
                area_code=(region.assigned_area_codes[0].strip().upper() if region.assigned_area_codes else ""),
                page_number=region.page_number,
                box=(region.box.x0, region.box.y0, region.box.x1, region.box.y1),
                tasks=[TaskDefinition(task.code, task.name, task.max_points, task.is_bonus) for task in tasks_of_region(exam, region)],
            )
            for region in exam.regions
        }

    def _current_correction_template(self) -> CorrectionTemplate | None:
        """Primary region of the current task: its first Superseiten-Bereich, reduced to that one task.

        The Supersymbol needs a page all persons share, so it works on this
        region; ``None`` if the task lives only in Einzelseiten-Bereiche (the
        Supersymbol is then unavailable).
        """
        code, _max_points = self._selected_correction_task()
        if code is None or self._current_exam is None:
            return None
        for region in regions_for_task(self._current_exam, code, None):
            template = self._correction_templates.get(region.region_id)
            if template is not None and not region.student_pdf:
                task = next((task for task in template.tasks if task.code == code), None)
                return CorrectionTemplate(template.region_id, template.area_code, template.page_number, template.box, [task] if task else [])
        return None

    def _current_correction_task_scope(self) -> CorrectionTemplate | None:
        """The current task as a one-task scope for "Fertig" and "alle bewertet" (independent of its regions)."""
        code, max_points = self._selected_correction_task()
        if code is None:
            return None
        return CorrectionTemplate(region_id="", area_code=code, page_number=0, box=(0.0, 0.0, 0.0, 0.0), tasks=[TaskDefinition(code, code, max_points, self._correction_task_is_bonus(code))])

    # --- segments --------------------------------------------------------------------

    def _segment_at(self, y: float) -> CorrectionSegment | None:
        """Segment whose image contains canvas height ``y`` (``None`` on a header/gap)."""
        return next((segment for segment in self._correction_segments if segment.y_offset <= y <= segment.y_offset + segment.height), None)

    def _segment_for_annotation(self, annotation: PdfAnnotation) -> CorrectionSegment | None:
        """Segment a mark belongs to, on the mark's page.

        A Seitenmarke (``page_level``) belongs only to the page segment of
        Schritt 2 (``holds_page_marks``), which in turn shows nothing else.
        A region mark belongs to the segment of its region (or a full-page
        preview without region); a legacy mark without region to a segment
        whose crop contains it.
        """
        for segment in self._correction_segments:
            if segment.page_number != annotation.page_number or segment.holds_page_marks != annotation.page_level:
                continue
            if annotation.page_level:
                return segment
            if annotation.region_id:
                if annotation.region_id == segment.region_id or not segment.region_id:
                    return segment
            elif point_in_box(annotation.x, annotation.y, segment.clip_box):
                return segment
        return None

    def _drag_target_segment(self, canvas_y: float, current: CorrectionSegment, *, moves_whole_group: bool, is_synced: bool) -> CorrectionSegment:
        """Segment a dragged mark belongs to now: the region under the cursor, or the one it is in.

        The mark switches region as soon as the cursor is over another
        region's crop (symbol and text alike). It keeps its segment
        ``current`` while the cursor is over a header, a gap, outside every
        crop, or over a segment without ``region_id``.
        A synced mark may only switch if its whole group moves along
        (``moves_whole_group``) and only into a Superseiten-Bereich: group
        members share one region, and "Durchdrücken" exists only there. An
        Alt-dragged or position-detached member therefore stays in its region.
        """
        candidate = self._segment_at(canvas_y)
        if candidate is None or candidate == current or not candidate.region_id:
            return current
        if is_synced and (not moves_whole_group or candidate.is_single_page):
            return current
        return candidate

    def _move_target_for_segment(self, segment: CorrectionSegment) -> MoveTarget:
        """`MoveTarget` of ``segment``: its region, page, rendered crop and the region's tasks."""
        region = next((item for item in self._current_exam.regions if item.region_id == segment.region_id), None)
        task_codes = tuple(region.task_codes) if region is not None else ()
        return MoveTarget(segment.region_id, segment.page_number, segment.clip_box, task_codes)

    def _canvas_to_pdf_coords(self, x: float, y: float, segment: CorrectionSegment | None = None) -> tuple[float, float] | None:
        """Canvas point -> PDF point of ``segment`` (default: the segment under ``y``)."""
        segment = segment or self._segment_at(y)
        if segment is None or segment.scale <= 0:
            return None
        return segment.clip_box[0] + x / segment.scale, segment.clip_box[1] + (y - segment.y_offset) / segment.scale

    def _pdf_to_canvas_coords(self, x: float, y: float, segment: CorrectionSegment | None) -> tuple[float, float] | None:
        """PDF point of ``segment`` -> canvas point."""
        if segment is None or segment.scale <= 0:
            return None
        return (x - segment.clip_box[0]) * segment.scale, segment.y_offset + (y - segment.clip_box[1]) * segment.scale

    def _install_single_segment(self, *, region_id: str, page_number: int, clip_box, scale: float, height: float, holds_page_marks: bool = False) -> None:
        """Full-page previews (Supersymbol; Schritt 2 with ``holds_page_marks``): exactly one segment at the canvas top."""
        self._correction_segments = [
            CorrectionSegment(region_id, page_number, tuple(map(float, clip_box)), scale, 0.0, height, holds_page_marks=holds_page_marks)
        ]

    def _render_correction_preview(self) -> None:
        """Render the correction view: in Schritt 2 the page (`_render_results_page`), else every region of the current task.

        Schritt 1: every region of the current task for the current person,
        stacked, and a notice if a page of the task is missing. Every re-render (person/task switch,
        zoom, undo, a placed mark) goes through here, so it always follows
        the current step; so does the module "Lösung" (`_refresh_solution_view`).
        """
        self._refresh_solution_view()
        self._refresh_checkbox_reading_button()
        if self._correction_in_results_step():
            self._render_results_page()
            return
        self._clear_correction_canvas()
        student = self._current_correction_student()
        code, _max_points = self._selected_correction_task()
        if self._current_exam is None or student is None or code is None:
            self._show_correction_notice("Keine Daten")
            return
        regions = regions_for_task(self._current_exam, code, student)
        missing = missing_task_pages(self._current_exam, code, student)
        missing_text = f"Seite {', '.join(map(str, missing))} fehlt im Scan" if missing else ""
        if not regions:
            why = missing_text or "für diese Person gibt es keinen Bereich"
            self._correction_canvas.create_text(12, 12, anchor=ui.NW, text=f"Aufgabe {code}: {why}.", tags=(NOTE_TAG,))
            self._color_correction_notes()
            self._show_correction_notice("")  # the canvas says it
            self._render_correction_annotations()
            return
        try:
            document = self._correction_document(student.pdf_filename)
            y, width = 0.0, 0.0
            for region in regions:
                page = student_page(document, student, region.page_number)
                clip = fitz.Rect(region.box.x0, region.box.y0, region.box.x1, region.box.y1).intersect(page.rect)
                if clip.is_empty:
                    clip = page.rect
                scale = self._correction_scale(clip.width)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False, annots=False)
                header = f"Seite {region.page_number}" + (" · Einzelseite" if region.student_pdf else "")
                later = region.page_number in student.added_pages
                heading = self._correction_canvas.create_text(2, y + (5 if later else 2), anchor=ui.NW, text=header, tags=(NOTE_TAG,))
                self._correction_heading_ends[region.region_id] = (self._correction_canvas.bbox(heading)[2] + 10.0, y + 2)
                y += _LABEL_HEADER_HEIGHT if later else _HEADER_HEIGHT
                self._show_page_image(pix, y)
                self._correction_segments.append(
                    CorrectionSegment(region.region_id, region.page_number, (clip.x0, clip.y0, clip.x1, clip.y1), scale, y, float(pix.height), bool(region.student_pdf))
                )
                y += pix.height + _GAP
                width = max(width, float(pix.width))
            self._color_correction_notes()
            self._correction_canvas.configure(scrollregion=(0, 0, width, y))
            self._render_correction_annotations()
            self._show_correction_notice(" · ".join(text for text in (missing_text, self._checkbox_notice()) if text))
        except Exception as exc:
            self._clear_correction_canvas()
            self._show_correction_notice(f"Fehler beim Zeichnen der Seite: {exc}")

    def _correction_document(self, pdf_filename: str) -> fitz.Document:
        """A student's PDF from the document cache; raises ``FileMissingError`` ("Datei fehlt: ...") if it is gone."""
        return self._pdf_documents.document(Path(self._current_exam.folder_path) / pdf_filename)
