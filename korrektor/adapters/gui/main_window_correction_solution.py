"""Korrektur, module "Lösung": the printed solution of the shown task beside the submission (Schulpilot Stufe 2.11).

What it shows: every region of the selected (sub)task on the exam's copy of the
printed solution (`template_copies.stored_solution`, layout
`CatalogLink.solution_layout`, `PrintLayout.regions_of`), stacked like the
submission's segments, scaled to the width of the right column. The solution
belongs to the task, not to the person: switching the person keeps the image,
only another task, another column width or another solution draws again
(`_solution_shown`).

When it is shown (one place, `_refresh_solution_view`): in Schritt 1 of the
correction, while the exam has a usable solution layout and its copy. Without
one - the Korrektor alone, no solution exported, the solution PDF outdated - the
module is hidden; nothing is guessed from an outdated print. A task the
solution does not contain says so in the module.

Called from `_render_correction_preview`, the one switch every re-render passes
(person, task, step, zoom, undo), and when the canvas changes its size.

The canvas asks for a small width only (`_REQUEST_WIDTH`) and fills the column:
the column follows what its content asks for (`_keep_correction_column_wide_enough`),
so an image that asked for its own width could never let the column shrink again.

GRENZE(loesung-breite): the solution is as wide as the column; a narrow column
makes it small (the divider gives it more room, there is no zoom of its own).
"""

from __future__ import annotations

from pathlib import Path

import fitz

from korrektor.adapters.gui.main_window_correction_panel import MODULE_SOLUTION
from korrektor.adapters.gui.pixmap_photo import photo_from_pixmap
from korrektor.core.domain.print_layout import LayoutRegion
from korrektor.infrastructure.repositories.template_copies import stored_solution

from bw_gui.runtime import on_resize, ui
from bw_gui.theming import canvas_text_fill, theme_canvas

_REQUEST_WIDTH = 120
_MAX_SCALE = 2.0  # px per pt: a narrow solution region is not blown up beyond readable print
_GAP = 6
_NOTE_TAG = "solution_note"


class MainWindowCorrectionSolutionMixin:
    """Builds and draws the module "Lösung" of the correction's right column."""

    def _build_correction_view_form_solution(self) -> None:
        """Create the module's canvas (hidden until an exam with a printed solution is corrected)."""
        self._solution_canvas = ui.Canvas(self._correction_module(MODULE_SOLUTION), width=_REQUEST_WIDTH, height=1, highlightthickness=0)
        theme_canvas(self._solution_canvas, self._tooltip_theme_key)
        self._solution_canvas.pack(fill=ui.X, expand=True)
        self._solution_photos: list[ui.PhotoImage] = []
        self._solution_shown: tuple[Path, str, int] | None = None
        on_resize(self._solution_canvas, lambda _event: self._refresh_solution_view())

    def _refresh_solution_view(self) -> None:
        """Show or hide the module and draw the solution of the selected task if anything it depends on changed.

        The one place that decides the module's visibility (see the module
        docstring). Drawing waits for a real width: a hidden or not yet laid
        out canvas reports 1 px, and its first resize event comes back here.
        """
        exam = self._current_exam
        path = stored_solution(exam) if exam is not None and self._correction_mode_active else None
        hidden = path is None or self._correction_in_results_step()
        self._correction_panel.set_module_hidden(MODULE_SOLUTION, hidden)
        if hidden:
            self._solution_shown = None
            return
        code, _max_points = self._selected_correction_task()
        width = self._solution_canvas.winfo_width()
        if code is None or width <= 1 or self._solution_shown == (path, code, width):
            return
        self._solution_shown = (path, code, width)
        self._draw_solution(path, code, exam.catalog_link.solution_layout.regions_of(code), width)

    def _draw_solution(self, path: Path, code: str, regions: tuple[LayoutRegion, ...], width: int) -> None:
        """Draw ``regions`` of the solution PDF at ``path`` below each other, ``width`` px wide; a note when there are none."""
        canvas = self._solution_canvas
        canvas.delete("all")
        self._solution_photos.clear()
        if not regions:
            self._solution_note(f"Zu {code} steht nichts in der Lösung.")
            return
        try:
            document = self._pdf_documents.document(path)
            y = 0
            for region in regions:
                page = document[region.page - 1]
                clip = fitz.Rect(region.box.x0, region.box.y0, region.box.x1, region.box.y1).intersect(page.rect)
                scale = min((width - 1) / clip.width, _MAX_SCALE)  # PyMuPDF rounds the pixmap up: never wider than the canvas
                pixmap = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False, annots=False)
                photo = photo_from_pixmap(self.tk_root, pixmap)
                self._solution_photos.append(photo)
                canvas.create_image(0, y, anchor=ui.NW, image=photo)
                y += pixmap.height + _GAP
            canvas.configure(height=max(1, y - _GAP))
        except Exception as exc:  # a damaged or vanished copy must not stop the correction
            canvas.delete("all")
            self._solution_photos.clear()
            self._solution_note(f"Die Lösung ließ sich nicht zeichnen: {exc}")

    def _solution_note(self, text: str) -> None:
        """One muted line in the module instead of an image."""
        canvas = self._solution_canvas
        item = canvas.create_text(2, 2, anchor=ui.NW, text=text, tags=(_NOTE_TAG,))
        canvas_text_fill(canvas, item, token="fg_muted")
        canvas.configure(height=canvas.bbox(item)[3] + 4)
