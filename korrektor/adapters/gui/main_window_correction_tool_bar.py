"""The tool bar beside the exam page (bw-gui ``ToolBar``): tools, colour, and what is kept of them.

The five signs for grading have a fixed place each, everything else shares a place with its group
(`TOOL_GROUPS`) and is in that group's drawer. The bar only shows the current tool
(``_correction_tool``) and colour (``_mark_color_hex``); `_choose_tool` and `_choose_mark_color`
are the one way to change them, for clicks and for keys.

The side of the bar, the pinned drawer and the sign each group shows are kept in
``AppRuntimeSettings`` (``correction_bar_*``), as raw values; what they mean is decided here.
"""

from __future__ import annotations

import base64
from collections.abc import Callable

from korrektor.adapters.gui.mark_pictures import mark_picture_png, swatch_png
from korrektor.core.domain.mark_colors import MARK_COLORS
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_tools import RATING_GROUP, SELECT_TOOL, TEXT_TOOL, TOOL_BY_KEY, TOOL_GROUPS, Tool

from bw_gui.contracts.screen_geometry import Point
from bw_gui.contracts.tool_bar import ToolBarMemory, ToolBarModel, ToolItem, ToolSlot
from bw_gui.menu import MenuItem, show_context_menu
from bw_gui.runtime import ui, widgets
from bw_gui.widgets import Checkbox, TileFace, ToolBar

COLOR_SLOT = "color"
TEXT_SLOT = "text"
BAR_SIDES = {"Rechts": "right", "Links": "left", "Unten": "bottom"}
"""Where the bar can stand: name for the user -> side of the ``ToolBar``. The first is the default."""
_CURSORS = {MarkKind.TEXT: "xterm", MarkKind.INK: "pencil"}
"""Mouse pointer over the page for tools that write or draw freehand."""


def bar_side(stored: str | None) -> str:
    """The stored side of the bar, or the default for anything unknown."""
    sides = tuple(BAR_SIDES.values())
    return stored if stored in sides else sides[0]


def bar_side_name(side: str) -> str:
    """What the user reads for a side of the bar."""
    return next(name for name, value in BAR_SIDES.items() if value == side)


def _tool_item(tool: Tool) -> ToolItem:
    """The tool as the bar shows it."""
    return ToolItem(tool.key, tool.label, shortcut=tool.shortcut)


def _tool_slots() -> list[ToolSlot]:
    """A place for each sign for grading, then one for each other group."""
    slots = [ToolSlot.single(_tool_item(tool)) for tool in RATING_GROUP.tools]
    for group in TOOL_GROUPS:
        if group is not RATING_GROUP:
            items = tuple(_tool_item(tool) for tool in group.tools)
            slots.append(ToolSlot(group.key, group.label, items, own_content=group.key == TEXT_SLOT, starts_group=len(slots) == len(RATING_GROUP.tools)))
    return slots


def _color_slot() -> ToolSlot:
    """The colours; the item's key is the colour value.

    A click only opens the drawer: using the current colour at once would already colour the
    selected marks, before another one is chosen.
    """
    items = tuple(ToolItem(value, name, choice=COLOR_SLOT) for name, value in MARK_COLORS.items())
    return ToolSlot(COLOR_SLOT, "Farbe", items, starts_group=True, opens_only=True)


class MainWindowCorrectionToolBarMixin:
    """The bar, the current tool and what is remembered of the bar."""

    def _build_correction_tool_bar(self, parent: widgets.Frame) -> None:
        """Create the bar and the place below the page for a pinned drawer; `_place_tool_bar` packs both around the canvas."""
        stored = self.deps.runtime_settings
        self._tool_bar_pictures: dict[tuple[str, str], ui.PhotoImage] = {}
        self._text_paper_box: Checkbox | None = None
        self._kept_tool_bar_memory: dict[str, object] = {
            "correction_bar_pinned": stored.correction_bar_pinned, "correction_bar_last_used": stored.correction_bar_last_used
        }
        self._tool_slot_keys = tuple(slot.key for slot in _tool_slots())
        self._tool_bar_model = ToolBarModel(
            (*_tool_slots(), _color_slot()),
            ToolBarMemory({slot: str(item) for slot, item in stored.correction_bar_last_used.items()}, stored.correction_bar_pinned),
        )
        self._tool_bar_model.select(self._correction_tool.key)
        self._tool_bar_model.select(self._mark_color_hex)
        self._tool_bar_pin_area = widgets.Frame(parent, style="Surface.TFrame")
        self._tool_bar = ToolBar(
            parent,
            self._tool_bar_model,
            face=self._tool_bar_face,
            on_use=self._use_tool_bar_item,
            on_menu=self._show_tool_bar_menu,
            fill=self._fill_tool_bar_drawer,
            pin_area=self._tool_bar_pin_area,
            on_pin=lambda _slot: self._keep_tool_bar_memory(),
            side=bar_side(stored.correction_bar_side),
            style="Surface.TFrame",
        )
        self._place_tool_bar()

    def _place_tool_bar(self) -> None:
        """Pack the bar at its edge of the page, the pinned drawer below the page, and the page into the rest."""
        side = self._tool_bar.side
        for widget in (self._tool_bar, self._tool_bar_pin_area, self._correction_canvas):
            widget.pack_forget()
        if side == "bottom":
            self._tool_bar.pack(side=ui.BOTTOM, fill=ui.X, pady=(4, 0))
        else:
            gap = (6, 0) if side == "right" else (0, 6)
            self._tool_bar.pack(side=side, fill=ui.Y, padx=gap)
        self._tool_bar_pin_area.pack(side=ui.BOTTOM, fill=ui.X)
        self._correction_canvas.pack(fill=ui.BOTH, expand=True)

    def _set_tool_bar_side(self, side: str) -> None:
        """Move the bar to another edge of the page and remember it."""
        if side == self._tool_bar.side:
            return
        self._tool_bar.set_side(side)
        self._place_tool_bar()
        self._change_settings(correction_bar_side=side)

    def _show_tool_bar_menu(self, _slot_key: str | None, at: Point) -> None:
        """Right click on the bar: where it stands."""
        items = [
            MenuItem("radio", f"Leiste {name.lower()}", lambda side=side: self._set_tool_bar_side(side), checked=side == self._tool_bar.side)
            for name, side in BAR_SIDES.items()
        ]
        self._tool_bar.close_drawer()
        show_context_menu(self._tool_bar, items, at)

    def _show_tools_on_bar(self, shown: bool) -> None:
        """Offer the tools (Schritt 1) or hide them (Schritt 2: a click inserts a value there); the colours stay."""
        self._tool_bar_model.set_hidden(() if shown else self._tool_slot_keys)
        self._tool_bar.refresh()

    # -- what the bar shows ------------------------------------------------------

    def _tool_bar_face(self, key: str) -> TileFace:
        """The picture of an item or slot: signs in the current colour, colours as a spot."""
        if key == SELECT_TOOL.key:
            return TileFace(icon="pointer")
        color = self._mark_color_hex
        if key == COLOR_SLOT:
            return self._kept_picture("", color, lambda: swatch_png(color))
        if key in MARK_COLORS.values():
            return self._kept_picture("", key, lambda: swatch_png(key))
        return self._kept_picture(key, color, lambda: mark_picture_png(TOOL_BY_KEY[key].icon, color))

    def _kept_picture(self, name: str, color_hex: str, draw: Callable[[], bytes]) -> TileFace:
        """The picture of this name in this colour, drawn once."""
        photo = self._tool_bar_pictures.get((name, color_hex))
        if photo is None:
            photo = ui.PhotoImage(master=self.tk_root, data=base64.b64encode(draw()).decode("ascii"), format="png")
            self._tool_bar_pictures[name, color_hex] = photo
        return TileFace(image=photo)

    def _fill_tool_bar_drawer(self, slot_key: str, area: widgets.Frame, _pinned: bool) -> None:
        """What a drawer holds besides its tiles: for texts, whether they lie on a light background."""
        if slot_key == TEXT_SLOT:
            self._text_paper_box = Checkbox(
                area, text="Heller Hintergrund", variable=self._text_paper_var, on_select=self._on_text_paper_ticked
            )
            self._text_paper_box.pack(anchor=ui.W, padx=4, pady=2)
            self._attach_hover_help(self._text_paper_box, label="Text auf hellen Grund legen, damit er über Handschrift lesbar bleibt: neue Texte und die ausgewählten")
            self._refresh_text_paper_box()

    # -- choosing ----------------------------------------------------------------

    def _use_tool_bar_item(self, key: str) -> None:
        """A click on a tile of the bar or a drawer."""
        if key in MARK_COLORS.values():
            self._choose_mark_color(key)
        else:
            self._set_correction_marker_tool(key)

    def _set_correction_marker_tool(self, tool_key: str) -> None:
        """Choose the tool with this key."""
        self._choose_tool(TOOL_BY_KEY[tool_key])

    def _choose_tool(self, tool: Tool) -> None:
        """From now on a press on a free spot of the page does what ``tool`` does (``_correction_tool``)."""
        self._correction_tool = tool
        self._tool_bar_model.select(tool.key)
        self._tool_bar.refresh()
        self._keep_tool_bar_memory()
        self._refresh_correction_cursor()

    def _show_mark_color(self, color_hex: str) -> None:
        """Use this colour for new marks and draw the signs on the bar in it."""
        self._mark_color_hex = color_hex
        self._tool_bar_model.select(color_hex)
        self._tool_bar.refresh()

    def _refresh_correction_cursor(self) -> None:
        """Text cursor or pencil over the page while a press there writes or draws (only Schritt 1 sets marks by click)."""
        cursor = "" if self._correction_in_results_step() else _CURSORS.get(self._correction_tool.kind, "")
        self._correction_canvas.configure(cursor=cursor)

    # -- remembering -------------------------------------------------------------

    def _keep_tool_bar_memory(self) -> None:
        """Store the pinned drawer and the sign each group shows; touches the file only if one of them changed."""
        memory = self._tool_bar_model.memory
        shown = {slot.key: memory.last_used.get(slot.key) for slot in self._tool_bar_model.all_slots if len(slot.items) > 1 and not slot.opens_only}
        kept = {"correction_bar_pinned": memory.pinned, "correction_bar_last_used": {slot: item for slot, item in shown.items() if item}}
        if kept != self._kept_tool_bar_memory:
            self._kept_tool_bar_memory = kept
            self._change_settings(**kept)
