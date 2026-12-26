from __future__ import annotations

from korrektor.adapters.gui.canvas_zoom import ZOOM_STEP_PERCENT
from korrektor.adapters.gui.ui_intents import UiIntent

from bw_gui.runtime import ui, widgets


class MainWindowZoomControlsMixin:
    """The "- + 100% Zoom: n%" buttons of the views that show their zoom level (Korrekturmodus, Zuschnitt)."""

    def _build_zoom_controls(self, parent: widgets.Frame, info_var: ui.StringVar) -> widgets.Frame:
        """Build the zoom buttons and the level; the caller packs the returned frame.

        Each button does what its key does (`_zoom_active_view`), which picks
        the active view itself - so no view passes its own callbacks.

        Args:
            parent: The view's action row.
            info_var: The view's level text (`canvas_zoom.zoom_text`).
        """
        frame = widgets.Frame(parent, style="Surface.TFrame")
        for text, delta, label, intent in (
            ("-", -ZOOM_STEP_PERCENT, "Zoom verkleinern", UiIntent.CORRECTION_ZOOM_OUT),
            ("+", ZOOM_STEP_PERCENT, "Zoom vergrößern", UiIntent.CORRECTION_ZOOM_IN),
            ("100%", None, "Zoom auf 100% setzen", UiIntent.CORRECTION_ZOOM_RESET),
        ):
            button = widgets.Button(
                frame, text=text, style="TButton", width=3 if delta is not None else None,
                command=lambda d=delta: self._zoom_active_view(d),
            )
            button.pack(side=ui.LEFT, padx=(8, 0))
            self._attach_hover_help(button, label=label, intent=intent)
        widgets.Label(frame, textvariable=info_var, style="Muted.TLabel").pack(side=ui.LEFT, padx=(8, 0))
        return frame
