from __future__ import annotations

from korrektor.adapters.gui.canvas_zoom import center_canvas_on, handle_canvas_wheel, stepped_zoom_percent, zoom_text


class MainWindowReadingZoomMixin:
    """Zuschnitt zoom, both steps: Strg++/-/0 (via `_zoom_active_view`), buttons and wheel; mechanics shared via `canvas_zoom`.

    100 % = the page `READING_PAGE_WIDTH` pixels wide (the view before zoom
    existed). The level belongs to the window, so it stays across pages,
    persons, both steps and exams, like in the Scan-Werkstatt. Regions keep
    their PDF coordinates; only ``_x_factor``/``_y_factor`` change with the
    rendered page (`_show_reading_page`).
    """

    def _change_reading_zoom(self, delta: int) -> None:
        """Strg++/- and Strg+wheel: one zoom step (clamped to the shared range)."""
        self._set_reading_zoom(stepped_zoom_percent(self._reading_zoom_percent, delta))

    def _reset_reading_zoom(self) -> None:
        """Strg+0: back to 100 %."""
        self._set_reading_zoom(100)

    def _set_reading_zoom(self, percent: int) -> None:
        """Take over a zoom level and render once Tk is idle (no-op if unchanged).

        Several notches of a fast wheel turn thus cost one rendering, not one
        each - a Superseite of a big class takes seconds.
        """
        if percent == self._reading_zoom_percent:
            return
        self._reading_zoom_percent = percent
        self._reading_zoom_info_var.set(zoom_text(percent))
        self._reading_zoom_renders.mark("page", self._render_reading_zoom)

    def _render_reading_zoom(self) -> None:
        """Render the page at the new level; what was in the middle of the canvas stays there."""
        if self._zuschnitt_step() is None:
            return
        canvas = self._reading_canvas
        # Page point (PDF points) in the middle, still with the factors of the page shown before.
        x = canvas.canvasx(canvas.winfo_width() / 2) * self._x_factor
        y = canvas.canvasy(canvas.winfo_height() / 2) * self._y_factor
        self._rerender_active_page()
        if self._canvas_image_id is not None:
            size = (self._render_photo.width(), self._render_photo.height())
            center_canvas_on(canvas, x / self._x_factor, y / self._y_factor, size)

    def _on_canvas_mousewheel(self, event):
        """Wheel over the page: scroll (Shift sideways), Strg zooms; ``None`` outside the Zuschnitt."""
        if self._zuschnitt_step() is None:
            return None
        return handle_canvas_wheel(self._reading_canvas, event, self._change_reading_zoom)
