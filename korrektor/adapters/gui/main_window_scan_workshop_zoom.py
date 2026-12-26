from __future__ import annotations

from korrektor.adapters.gui.canvas_zoom import center_canvas_on, handle_canvas_wheel, stepped_zoom_percent


class MainWindowScanWorkshopZoomMixin:
    """Scan-Werkstatt zoom: Strg++/-/0 (via `_zoom_active_view`) and the wheel; range, step and wheel shared via `canvas_zoom`.

    100 % = the whole page fitted into the canvas (the view before zoom
    existed). Larger values make the page bigger than the canvas, which then
    scrolls (wheel, Shift+wheel). Every zoom change centres the view on the
    crosshair - the user's reference point when aligning a page. The level
    lives on the view, so it stays across pages, persons and sessions.
    """

    def _change_scan_zoom(self, delta: int) -> None:
        """Strg++/- and Strg+wheel: one zoom step (clamped to the shared range)."""
        self._set_scan_zoom(stepped_zoom_percent(self._scan_view.zoom_percent, delta))

    def _reset_scan_zoom(self) -> None:
        """Strg+0: back to the fitted whole page."""
        self._set_scan_zoom(100)

    def _set_scan_zoom(self, percent: int) -> None:
        """Apply a zoom level, re-render and centre on the crosshair (no-op if unchanged)."""
        view = self._scan_view
        if percent == view.zoom_percent:
            return
        view.zoom_percent = percent
        self._render_scan_workshop()
        self._center_scan_on_crosshair()

    def _center_scan_on_crosshair(self) -> None:
        """Scroll so the crosshair sits in the middle of the canvas (`center_canvas_on`)."""
        view = self._scan_view
        left, top, width, height = view.image_box
        fraction_x, fraction_y = self._scan_session.crosshair
        center_canvas_on(view.canvas, left + fraction_x * width, top + fraction_y * height, view.scroll_size)

    def _on_scan_mousewheel(self, event):
        """Wheel over the page: scroll (Shift sideways), Strg zooms; ``None`` outside the Scan-Werkstatt."""
        if not self._scan_active():
            return None
        return handle_canvas_wheel(self._scan_view.canvas, event, self._change_scan_zoom)
