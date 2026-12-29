from __future__ import annotations

from korrektor.adapters.gui.canvas_zoom import handle_canvas_wheel, stepped_zoom_percent, zoom_text

UNMAPPED_WIDTH_PX = 560
"""Assumed width of the canvas while it is not on the screen yet."""
MAX_FIT_SCALE = 3.0
"""Pixels per PDF point at 100 % at most: a narrow Bereich does not become a giant one."""
_REDRAW_AFTER_MS = 150


class MainWindowCorrectionZoomMixin:
    """Scale of the page on the correction canvas: at 100 % it fills the width (range, step and wheel behaviour shared via `canvas_zoom`)."""

    _correction_redraw_id: str | None = None
    _correction_drawn_width = 0

    def _correction_scale(self, width_pt: float) -> float:
        """Pixels per PDF point for a page or crop of this width, at the current zoom."""
        width = self._correction_canvas.winfo_width()
        fitted = (width if width > 1 else UNMAPPED_WIDTH_PX) / max(width_pt, 1.0)
        return min(fitted, MAX_FIT_SCALE) * self._correction_zoom_percent / 100.0

    def _on_correction_canvas_resized(self, event) -> None:
        """The canvas got wider or narrower: draw the page anew once it rests, not at every pixel."""
        if self._correction_redraw_id is not None:
            self.after_cancel(self._correction_redraw_id)
            self._correction_redraw_id = None
        if event.width != self._correction_drawn_width:
            self._correction_redraw_id = self.after(_REDRAW_AFTER_MS, self._fit_correction_page)

    def _fit_correction_page(self) -> None:
        """Draw what is shown in the width there is now; the same part of it stays in view. A running drag is waited for."""
        self._correction_redraw_id = None
        if not self._correction_mode_active or self._correction_canvas.winfo_width() == self._correction_drawn_width:
            return
        if self._mark_gesture is not None:
            self._correction_redraw_id = self.after(_REDRAW_AFTER_MS, self._fit_correction_page)
            return
        top = self._correction_canvas.yview()[0]
        if self._supersymbol_filter_active:
            self._show_supersymbol_matches()
        else:
            self._render_correction_preview()
        self._correction_canvas.yview_moveto(top)

    def _refresh_correction_zoom_label(self) -> None:
        self._correction_zoom_info_var.set(zoom_text(self._correction_zoom_percent))

    def _change_correction_zoom(self, delta: int) -> None:
        """Change the correction zoom level, cancelling any active Supersymbol filter."""
        target = stepped_zoom_percent(self._correction_zoom_percent, delta)
        if target == self._correction_zoom_percent:
            return
        self._correction_zoom_percent = target
        self._refresh_correction_zoom_label()
        # Cancel first: _render_correction_preview() below would otherwise
        # silently overwrite the filtered composite's coordinate mapping
        # (`_correction_segments`) while a click would still
        # be treated as a Supersymbol placement, misplacing it.
        self._cancel_supersymbol_filter()
        self._render_correction_preview()

    def _reset_correction_zoom(self) -> None:
        """Reset correction zoom to 100%, cancelling any active Supersymbol filter."""
        if self._correction_zoom_percent == 100:
            return
        self._correction_zoom_percent = 100
        self._refresh_correction_zoom_label()
        self._cancel_supersymbol_filter()
        self._render_correction_preview()

    def _on_correction_mousewheel(self, event):
        """Mouse wheel over the correction canvas: Strg zooms, Shift scrolls sideways (`handle_canvas_wheel`)."""
        if self._active_view != "correction" or not self._correction_mode_active:
            return None
        return handle_canvas_wheel(self._correction_canvas, event, self._change_correction_zoom)
