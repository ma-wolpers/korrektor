"""Right click on a free spot of the page: every sign at the pointer (bw-gui ``ToolBar.open_toolbox``).

What is picked is set at once where the user clicked; the tool chosen on the bar stays. Only
tools that need a stroke of the mouse are chosen instead, and a colour is one for all new marks.
The toolbox offers the places of the bar, so a new tool is in it by itself.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import partial

from korrektor.adapters.gui.main_window_correction_tool_bar import COLOR_SLOT, PASTE_SLOT, TEXT_SLOT, TOOL_SLOT_KEYS
from korrektor.adapters.gui.main_window_types import CorrectionSegment
from korrektor.adapters.gui.mark_gesture import Point as CanvasPoint
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.mark_colors import MARK_COLORS
from korrektor.core.domain.mark_tools import TOOL_BY_KEY, Tool

from bw_gui.contracts.screen_geometry import Point
from bw_gui.runtime import ui, widgets
from bw_gui.widgets import ButtonRows

_TITLE = "Direkt an diese Stelle setzen"
_SLOTS = (*(key for key in TOOL_SLOT_KEYS if key != TEXT_SLOT), COLOR_SLOT, TEXT_SLOT, PASTE_SLOT)
"""What changes its height (the texts) stands below the signs, so those are always at the same place."""


class MainWindowCorrectionToolboxMixin:
    """The toolbox at the pointer."""

    def _open_correction_toolbox(self, at: Point, place: CanvasPoint, segment: CorrectionSegment) -> None:
        """Offer every sign, the colours, the ready texts and pasting.

        Args:
            at: The click on the screen.
            place: The same place on the canvas. It is only valid while the page stays as it is:
                `_clear_correction_canvas` closes the toolbox.
            segment: The Bereich that was clicked.
        """
        self._tool_bar.open_toolbox(
            at,
            _SLOTS,
            partial(self._use_in_toolbox, at, place, segment),
            title=_TITLE,
            fill=lambda slot_key, area: self._fill_toolbox(slot_key, area, place, segment),
        )

    def _use_in_toolbox(self, at: Point, place: CanvasPoint, segment: CorrectionSegment, key: str) -> None:
        """What a click on a tile does; after a colour the toolbox is there again, for the sign it is meant for."""
        if key in MARK_COLORS.values():
            self._choose_mark_color(key)
            self._open_correction_toolbox(at, place, segment)
            return
        tool: Tool = TOOL_BY_KEY[key]
        hint = self._drawing_hint(tool)
        if hint is None:
            self._use_tool_at(tool, *place)
        else:
            self._choose_tool(tool)
            self._status_var.set(f"{tool.label} gewählt: {hint}")

    def _fill_toolbox(self, slot_key: str, area: widgets.Frame, place: CanvasPoint, segment: CorrectionSegment) -> None:
        """The ready texts, and the button for pasting."""
        if slot_key == TEXT_SLOT:
            rows = ButtonRows(area)
            rows.pack(fill=ui.X, padx=2)
            self._show_ready_texts(rows, self._ready_texts(), lambda text: self._after_toolbox(lambda: self._set_ready_text(*place, text)))
        if slot_key == PASTE_SLOT:
            button = widgets.Button(
                area,
                text=self._menu_label("Einfügen", UiIntent.CORRECTION_PASTE_ANNOTATION),
                style="Row.Tile.TButton",
                state=ui.NORMAL if self._annotation_clipboard else ui.DISABLED,
                takefocus=False,
                command=lambda: self._after_toolbox(lambda: self._paste_correction_annotation(segment)),
            )
            button.pack(fill=ui.X, padx=2, pady=(2, 0))

    def _after_toolbox(self, act: Callable[[], object]) -> None:
        """Close the toolbox, then ``act``: what follows may open something of its own."""
        self._tool_bar.close_drawer()
        act()
