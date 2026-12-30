from __future__ import annotations

from korrektor.adapters.gui.mark_layer import MarkLayer

from bw_gui.contracts.pointer import Button
from bw_gui.runtime import bind_click, bind_drag, bind_wheel, on_resize, ui, widgets
from bw_gui.theming import theme_canvas
from bw_gui.widgets import TransformFrame


class MainWindowCorrectionMarkersMixin:
    """The correction canvas with the tool bar and the right column."""

    def _build_correction_view_canvas(self) -> None:
        """Canvas with the tool bar beside it (left) and module column (right) of the correction view."""
        correction_split = widgets.PanedWindow(self._correction_view, orient=ui.HORIZONTAL)
        correction_split.pack(fill=ui.BOTH, expand=True)
        self._correction_split = correction_split

        correction_canvas_panel = widgets.Frame(correction_split, style="Surface.TFrame", padding=(0, 0, 8, 0))
        # The right column is a bw-gui ModulePanel (`main_window_correction_panel.py`):
        # modules the user arranges below each other, side by side or as tabs; the
        # whole column scrolls (one ScrollableFrame inside), modules never on their own.
        # Every form builder targets its module's content (`_correction_module`).
        correction_split.add(correction_canvas_panel, weight=1)  # the scan gets all free width ...
        correction_split.add(self._build_correction_panel(correction_split), weight=0)  # ... the column what it needs
        on_resize(self._correction_panel.scroll.content, lambda _event: self._keep_correction_column_wide_enough())

        self._correction_canvas = ui.Canvas(correction_canvas_panel, width=520, height=360)
        theme_canvas(self._correction_canvas, self._tooltip_theme_key)
        self._mark_layer = MarkLayer(self._correction_canvas)
        self._mark_frame = TransformFrame(self._correction_canvas)
        self._build_mark_text_editor()
        self._build_correction_history()
        self._build_correction_tool_bar(correction_canvas_panel)
        bind_wheel(self._correction_canvas, self._on_correction_mousewheel)
        on_resize(self._correction_canvas, self._on_correction_canvas_resized)
        # Press = select/place (threshold 0), move = live drag, release = commit. A drag
        # aborted by focus loss commits like a release, so the live-moved position and
        # the persisted state never diverge.
        bind_drag(
            self._correction_canvas,
            on_start=self._on_correction_canvas_press,
            on_move=self._on_correction_canvas_drag,
            on_end=self._on_correction_canvas_release,
            on_cancel=self._on_correction_canvas_cancel,
            cancel_on_escape=True,
            on_double=self._on_correction_canvas_double,
        )
        bind_click(self._correction_canvas, self._on_correction_canvas_menu, button=Button.SECONDARY)

    def _keep_correction_column_wide_enough(self) -> None:
        """Never let the right column be narrower than its content asks: move the divider by the shortfall.

        A ttk pane of weight 0 keeps the width of its first layout and does not
        follow a larger request later (spike 2026-12-30), and the column's
        `ScrollableFrame` fills the width it is given instead of asking for its
        content's. The content is built after that first layout and changes with
        task and person (title row with "Bearbeiten…" and the switch, the
        checklist), so without this it was squeezed. Runs whenever the content
        changes size; a column dragged wider than needed stays as it is, the
        scan keeps the rest.
        """
        panel = self._correction_panel
        scroll = panel.scroll
        if panel.winfo_width() <= 1 or scroll.canvas.winfo_width() <= 1:
            return
        needed = scroll.content.winfo_reqwidth() + (panel.winfo_width() - scroll.canvas.winfo_width())
        shortfall = needed - panel.winfo_width()
        if shortfall > 0:
            self._correction_split.sashpos(0, max(0, self._correction_split.sashpos(0) - shortfall))
