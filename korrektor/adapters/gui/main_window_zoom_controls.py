from __future__ import annotations

from korrektor.adapters.gui.canvas_zoom import ZOOM_STEP_PERCENT
from korrektor.adapters.gui.ui_intents import UiIntent

from bw_gui.runtime import ui, widgets


class MainWindowZoomControlsMixin:
    """The "- + 100% Zoom: n%" buttons of the views that show their zoom level (Korrekturmodus, Zuschnitt)."""

    def _build_zoom_controls(self, parent: widgets.Frame, info_var: ui.StringVar) -> widgets.Frame:
        """Build "− 100 % +"; the caller packs the returned frame. A click on the level resets it.

        Each button does what its key does (`_zoom_active_view`), which picks
        the active view itself - so no view passes its own callbacks.

        Args:
            parent: The view's action row.
            info_var: The view's level text (`canvas_zoom.zoom_text`).
        """
        frame = widgets.Frame(parent, style="Surface.TFrame")
        for text, delta, label, intent in (
            ("−", -ZOOM_STEP_PERCENT, "Zoom verkleinern", UiIntent.CORRECTION_ZOOM_OUT),
            (None, None, "Zoom auf 100 % setzen", UiIntent.CORRECTION_ZOOM_RESET),
            ("+", ZOOM_STEP_PERCENT, "Zoom vergrößern", UiIntent.CORRECTION_ZOOM_IN),
        ):
            shown = {"text": text, "width": 3} if text else {"textvariable": info_var, "width": 6}
            button = widgets.Button(frame, style="TButton", takefocus=False, command=lambda d=delta: self._zoom_active_view(d), **shown)
            button.pack(side=ui.LEFT, padx=(0 if delta == -ZOOM_STEP_PERCENT else 2, 0))
            self._attach_hover_help(button, label=label, intent=intent)
        return frame
