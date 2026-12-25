from __future__ import annotations

from pathlib import Path
from typing import Sequence

import fitz

from korrektor.core.domain.models import StudentExam
from korrektor.infrastructure.imaging.page_raster import array_to_pixmap, dark_wins, pixmap_to_array
from korrektor.infrastructure.pdf.student_page import student_page

from bw_gui.files import query
from bw_gui.runtime import ui


class MainWindowPageRenderMixin:
    """Page rendering shared by Zuschnitt, Extraseiten and Namen: single page, Superseite composite, wheel direction.

    Moved out of `main_window_region_editor.py` (file-size rule) without changes;
    `_build_superposed_pixmap` stays the pure computation and the display functions
    keep their own coordinate conventions (see docs/ARCHITEKTUR.md).
    """

    def _build_superposed_pixmap(
        self,
        *,
        students: Sequence[StudentExam],
        page_number: int,
        target_width: float = 520.0,
    ) -> tuple[fitz.Pixmap, fitz.Rect, int] | None:
        """Composite one whole page across many students' PDFs into a dark-wins grayscale pixmap.

        The composite itself is `page_raster.dark_wins` (numpy), the one
        Superseite rule shared with the Scan-Werkstatt overlay; pages whose
        size differs from the first rendered one are left out, as before.

        The shared technical mechanism behind every Superseite use (Einlesemodus,
        Namenmodus region alignment, Supersymbol's filtered view, the Superseite
        of Korrektur-Schritt 2): pure computation over "which students, which
        page" with no canvas/Tkinter side effects, so each caller can display
        the result on its own canvas with its own coordinate/scale convention
        (see `_render_superposed_page` for the Einlesemodus/Namenmodus
        reading-canvas display, and `_render_supersymbol_filtered_page` /
        `_render_results_page` for the correction canvas - they use different
        coordinate systems and must not be forced to share display code, only
        this math).

        Returns `None` if no page of any student could be rendered.
        """
        if self._current_exam is None:
            return None

        pixmaps: list[fitz.Pixmap] = []
        reference_rect: fitz.Rect | None = None

        for student in students:
            if not student.has_page(page_number):
                continue
            pdf_path = Path(self._current_exam.folder_path) / student.pdf_filename
            if not query.exists(pdf_path):
                continue

            try:
                document = self._pdf_documents.document(pdf_path)
            except Exception:
                continue

            try:
                page = student_page(document, student, page_number)
            except Exception:
                continue

            if reference_rect is None:
                reference_rect = page.rect
            scale = target_width / max(reference_rect.width, 1.0)

            try:
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY, alpha=False)
            except Exception:
                continue

            if not pixmaps:
                pixmaps.append(pix)
                continue

            first = pixmaps[0]
            if pix.width == first.width and pix.height == first.height and pix.n == first.n:
                pixmaps.append(pix)

        if not pixmaps or reference_rect is None:
            return None

        merged_pixmap = array_to_pixmap(dark_wins([pixmap_to_array(pix) for pix in pixmaps]))
        # Keep the PPM/PhotoImage encoding local to callers (each targets a
        # different Tkinter Canvas) - return the raw merged pixmap, the
        # reference page rect callers need for their own scale-factor math,
        # and the number of students actually merged into it (for "Quellen: N").
        return merged_pixmap, reference_rect, len(pixmaps)

    def _preload_neighbour_pdf(self, student_indices: Sequence[int], position: int, direction: int) -> None:
        """Preload the PDF of the person one step after ``position`` in ``direction`` (S2b, decision 47).

        Args:
            student_indices: The order the user turns through (indices into
                ``exam.students``; the correction mode's filtered list or all).
            position: The current place in ``student_indices``.
            direction: ``+1`` or ``-1`` - the way the user last turned; wraps
                around like the navigation itself.

        Only bytes are read in the background (`PdfDocumentCache.preload`);
        nothing happens with fewer than two people or without an open exam.
        """
        if self._current_exam is None or len(student_indices) < 2:
            return
        student = self._current_exam.students[student_indices[(position + direction) % len(student_indices)]]
        self._pdf_documents.preload(Path(self._current_exam.folder_path) / student.pdf_filename)

    def _render_pdf_page(self, *, student: StudentExam, page_number: int) -> None:
        if self._current_exam is None:
            return

        pdf_path = Path(self._current_exam.folder_path) / student.pdf_filename
        if not query.exists(pdf_path):
            self._reading_info_var.set(f"Datei fehlt: {student.pdf_filename}")
            self._reading_canvas.delete("all")
            return

        document = self._pdf_documents.document(pdf_path)

        try:
            page = student_page(document, student, page_number)
            page_rect = page.rect
            target_width = 520.0
            scale = target_width / max(page_rect.width, 1.0)
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)

            self._x_factor = page_rect.width / max(pix.width, 1)
            self._y_factor = page_rect.height / max(pix.height, 1)

            self._render_photo = ui.PhotoImage(master=self.tk_root, data=pix.tobytes("ppm"), format="ppm")
            self._reading_canvas.configure(width=pix.width, height=pix.height)
            self._reading_canvas.delete("all")
            self._canvas_image_id = self._reading_canvas.create_image(0, 0, anchor=ui.NW, image=self._render_photo)
            self._reading_canvas.configure(scrollregion=(0, 0, pix.width, pix.height))
        except Exception as exc:
            self._reading_canvas.delete("all")
            self._reading_info_var.set(f"Fehler beim PDF-Rendering: {exc}")
            return

        self._draw_existing_regions(student.pdf_filename, page_number)
