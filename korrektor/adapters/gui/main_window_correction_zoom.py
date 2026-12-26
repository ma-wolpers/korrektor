from __future__ import annotations

from korrektor.adapters.gui.canvas_zoom import handle_canvas_wheel, stepped_zoom_percent, zoom_text


class MainWindowCorrectionZoomMixin:
    """Korrekturmodus zoom (range, step and wheel behaviour shared via `canvas_zoom`)."""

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
