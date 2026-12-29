"""Correction marker palette: colour choice and one image button per tool (`mark_tools`: symbols, pen and text).

The buttons show the symbols exactly as they will be drawn (``mark_renderer``), in
the currently chosen marker colour (re-rendered when the colour changes; a coloured
icon stays visible on light and dark themes). The tooltip names the symbol and its
keyboard shortcut. Moved out of ``main_window_correction_markers.py`` (file-size rule)
when the catalog (``korrektor/core/domain/mark_symbols.py``) replaced the former
``CORRECTION_MARKER_TOOLS`` tuple.
"""

from __future__ import annotations

import base64
import io

from korrektor.adapters.gui.main_window_correction_panel import MODULE_MARKS
from korrektor.core.domain.mark_colors import MARK_COLORS
from korrektor.core.domain.mark_geometry import InkPath
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_tools import MARK_TOOL_BY_KEY, MARK_TOOLS, MarkTool
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle, render_mark_image

from bw_gui.runtime import on_combobox_select, ui, widgets
from bw_gui.widgets import Checkbox, FlowFrame

PALETTE_STYLE = "TButton"
# The icon carries the marker colour, so the chosen symbol gets an accent frame on a
# soft tint (bw-gui ``SelectedTile.TButton``), not a full accent fill that would
# swallow the icon (pink on terracotta).
PALETTE_ACTIVE_STYLE = "SelectedTile.TButton"
# Fixed inner padding of every symbol button: overrides the (different) style
# paddings, so highlighting a button never changes its size.
PALETTE_BUTTON_PADDING = (4, 3)
ICON_BOX_PX = (30, 22)
ICON_FONT_PT = 14.0
_CURSORS = {MarkKind.TEXT: "xterm", MarkKind.INK: "pencil"}
"""Mouse pointer over the page for tools that write or draw freehand."""


def shortcut_display(shortcut: str) -> str:
    """Tooltip text of a catalog shortcut: ``"t"`` -> ``"T"``, ``"T"`` -> ``"Umschalt+T"``."""
    if shortcut.isalpha() and shortcut.isupper():
        return f"Umschalt+{shortcut}"
    return shortcut.upper()


def palette_icon_png(icon: str | InkPath, color_hex: str) -> bytes:
    """A symbol's content or a sample stroke rendered and shrunk to fit ``ICON_BOX_PX`` (PNG bytes)."""
    if isinstance(icon, InkPath):
        style = MarkStyle(MarkKind.INK.value, "", color_hex, ICON_FONT_PT, geometry=icon)
    else:
        style = MarkStyle.of_symbol(icon, color_hex, ICON_FONT_PT)
    image = render_mark_image(style, 2.0)
    image.thumbnail(ICON_BOX_PX)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


class MainWindowCorrectionMarkerPaletteMixin:
    """Colour combobox, symbol buttons and the current-tool state."""

    def _build_correction_view_form_markers(self) -> None:
        """Module "Markierungen": colour, light background of texts, and the tools in two groups, "Symbole" and "Zeichnen" (`MarkTool.draws`).

        Each group is a ``FlowFrame``: as many buttons per row as the column is wide
        (narrow in the side-by-side layout, wide below each other). The chosen
        symbol is highlighted (``SelectedTile.TButton``: accent frame, the icon in the
        marker colour stays on a light tint) instead of being named
        in a permanent text line; every button has the same fixed inner padding,
        so the highlight never changes its size and the grid never re-flows.
        """
        marker_controls = widgets.Frame(self._correction_module(MODULE_MARKS), style="Surface.TFrame")
        marker_controls.pack(fill=ui.X)

        color_row = FlowFrame(marker_controls, gap_x=12, gap_y=4, style="Surface.TFrame")
        color_row.pack(fill=ui.X)
        color = color_row.add(widgets.Frame(color_row, style="Surface.TFrame"))
        widgets.Label(color, text="Farbe", style="Muted.TLabel").pack(side=ui.LEFT)
        color_combo = widgets.Combobox(
            color,
            textvariable=self._correction_marker_color_name_var,
            values=tuple(MARK_COLORS),
            state="readonly",
            width=12,
        )
        color_combo.pack(side=ui.LEFT, padx=(8, 0))
        on_combobox_select(color_combo, self._on_correction_marker_color_changed)
        self._text_paper_box = color_row.add(
            Checkbox(color_row, text="Heller Hintergrund", variable=self._text_paper_var, on_select=self._on_text_paper_ticked)
        )
        self._attach_hover_help(self._text_paper_box, label="Text auf hellen Grund legen, damit er über Handschrift lesbar bleibt: neue Texte und die ausgewählten")

        palette = widgets.Frame(marker_controls, style="Surface.TFrame")
        palette.pack(fill=ui.X)
        self._marker_palette = palette  # hidden in Korrektur-Schritt 2 (a click inserts a value there)
        self._marker_color_row = color_row
        self._marker_palette_buttons: dict[str, widgets.Button] = {}
        self._marker_palette_photos: list[ui.PhotoImage] = []
        self._add_tool_group("Symbole", [tool for tool in MARK_TOOLS if not tool.draws])
        self._add_tool_group("Zeichnen", [tool for tool in MARK_TOOLS if tool.draws])
        self._refresh_marker_palette_icons()
        self._refresh_marker_palette_selection()

    def _add_tool_group(self, title: str, tools: list[MarkTool]) -> None:
        """One titled group of tool buttons below the ones already there."""
        widgets.Label(self._marker_palette, text=title, style="Muted.TLabel").pack(anchor=ui.W, pady=(6, 2))
        grid = FlowFrame(self._marker_palette, gap_x=4, gap_y=4, style="Surface.TFrame")
        grid.pack(fill=ui.X)
        for tool in tools:
            button = grid.add(widgets.Button(
                grid,
                style=PALETTE_STYLE,
                padding=PALETTE_BUTTON_PADDING,
                takefocus=False,
                command=lambda value=tool.key: self._set_correction_marker_tool(value),
            ))
            self._attach_hover_help(button, label=f"Markierung: {tool.label}", shortcut=shortcut_display(tool.shortcut))
            self._marker_palette_buttons[tool.key] = button

    def _refresh_marker_palette_selection(self) -> None:
        """Highlight the button of the current symbol (the one a canvas click places)."""
        for key, button in self._marker_palette_buttons.items():
            button.configure(style=PALETTE_ACTIVE_STYLE if key == self._correction_marker_tool_key else PALETTE_STYLE)

    def _show_marker_palette(self, shown: bool) -> None:
        """Show the tools (Schritt 1) or hide them (Schritt 2: a click inserts a value there)."""
        if not shown:
            self._marker_palette.pack_forget()
        elif not self._marker_palette.winfo_manager():
            self._marker_palette.pack(fill=ui.X, after=self._marker_color_row)

    def _refresh_marker_palette_icons(self) -> None:
        """(Re-)draw every palette icon in the current marker colour."""
        color_hex = self._current_marker_color_hex()
        self._marker_palette_photos.clear()
        for tool in MARK_TOOLS:
            png = palette_icon_png(tool.icon, color_hex)
            photo = ui.PhotoImage(master=self.tk_root, data=base64.b64encode(png).decode("ascii"), format="png")
            self._marker_palette_photos.append(photo)
            self._marker_palette_buttons[tool.key].configure(image=photo)

    def _mark_tool(self) -> MarkTool:
        """What a click on a free spot of the page sets."""
        return MARK_TOOL_BY_KEY[self._correction_marker_tool_key]

    def _set_correction_marker_tool(self, tool_key: str) -> None:
        """Make ``tool_key`` the tool of a canvas click (unknown keys are ignored)."""
        tool = MARK_TOOL_BY_KEY.get(tool_key)
        if tool is None:
            return
        self._correction_marker_tool_key = tool_key
        # Status text for the tool's key (`_on_marker_tool_key`); the palette shows the highlight.
        self._correction_marker_info_var.set(f"Markierung: {tool.label} ({shortcut_display(tool.shortcut)})")
        self._refresh_marker_palette_selection()
        self._refresh_correction_cursor()

    def _refresh_correction_cursor(self) -> None:
        """Text cursor or pencil over the page while a press there writes or draws (only Schritt 1 sets marks by click)."""
        cursor = "" if self._correction_in_results_step() else _CURSORS.get(self._mark_tool().kind, "")
        self._correction_canvas.configure(cursor=cursor)
