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

from korrektor.adapters.gui.main_window_correction_history import PINNED_ROWS, UNDO_SLOT
from korrektor.adapters.gui.main_window_correction_look import FONT_SLOT
from korrektor.adapters.gui.main_window_correction_text_edit import one_line
from korrektor.adapters.gui.mark_pictures import mark_picture_png, swatch_png
from korrektor.adapters.gui.tool_bar_command import ToolBarCommand
from korrektor.adapters.gui.ui_intents import UiIntent
from korrektor.core.domain.mark_colors import MARK_COLORS
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_tools import RATING_GROUP, SELECT_TOOL, TEXT_TOOL, TOOL_BY_KEY, TOOL_GROUPS, Tool, text_tool

from bw_gui.contracts.screen_geometry import Point
from bw_gui.contracts.tool_bar import ToolBarMemory, ToolBarModel, ToolItem, ToolKind, ToolSlot
from bw_gui.menu import MenuItem, show_context_menu
from bw_gui.runtime import ui, widgets
from bw_gui.widgets import ButtonRow, ButtonRows, Checkbox, TileFace, ToolBar

COLOR_SLOT = "color"
TEXT_SLOT = "text"
SELECT_SLOT = "select"
PASTE_SLOT = "paste"
"""Pasting where the user clicked; only the toolbox at the pointer shows it."""
_SELECT_HELP = (
    "Mehrere auswählen: auf freier Stelle einen Rahmen ziehen (mit einem anderen Werkzeug dabei Umschalt halten) oder Umschalt+Klick. "
    "Strg+Ziehen zieht eine Kopie heraus"
)
BAR_SIDES = {"Rechts": "right", "Links": "left", "Unten": "bottom"}
"""Where the bar can stand: name for the user -> side of the ``ToolBar``. The first is the default."""
_CURSORS = {MarkKind.TEXT: "xterm", MarkKind.INK: "pencil"}
"""Mouse pointer over the page for tools that write or draw freehand."""
_ROW_CHARS = 40
"""So much of a ready text stands on its line; the tooltip has it all."""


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


def _rating_slots() -> tuple[ToolSlot, ...]:
    """A place for each sign for grading."""
    return tuple(ToolSlot.single(_tool_item(tool)) for tool in RATING_GROUP.tools)


def _select_slot(commands: tuple[ToolBarCommand, ...], *, with_tool: bool) -> ToolSlot:
    """The tool "Auswählen" with everything that can be done to the selected marks.

    Without the tool (Schritt 2, where a click on a free spot inserts a value) none of the
    commands is the obvious one, so a click only opens the drawer.
    """
    items = tuple(command.item for command in commands)
    if with_tool:
        items = (_tool_item(SELECT_TOOL), *items)
    return ToolSlot(SELECT_SLOT, "Auswählen", items, own_content=True, starts_group=True, opens_only=not with_tool)


def _group_slots() -> tuple[ToolSlot, ...]:
    """A place for each of the other groups."""
    return tuple(
        ToolSlot(group.key, group.label, tuple(_tool_item(tool) for tool in group.tools), own_content=group.key == TEXT_SLOT)
        for group in TOOL_GROUPS
        if group.key not in (RATING_GROUP.key, SELECT_SLOT)
    )


TOOL_SLOT_KEYS = tuple(slot.key for slot in (*_rating_slots(), *_group_slots()))
"""The places of everything that puts a mark on the page, from top to bottom."""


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
        self._ready_text_rows: ButtonRows | None = None
        self._kept_tool_bar_memory: dict[str, object] = {
            "correction_bar_pinned": stored.correction_bar_pinned, "correction_bar_last_used": stored.correction_bar_last_used
        }
        self._selection_commands_on_bar = self._selection_commands()
        self._tool_bar_commands = {
            command.item.key: command for command in (*self._selection_commands_on_bar, *self._font_commands(), *self._history_commands())
        }
        self._tool_bar_model = ToolBarModel(
            self._tool_bar_slots(with_tools=True),
            ToolBarMemory({slot: str(item) for slot, item in stored.correction_bar_last_used.items()}, stored.correction_bar_pinned),
        )
        self._tool_bar_model.set_hidden((PASTE_SLOT,))
        self._tool_bar_model.select(self._correction_tool.key)
        self._tool_bar_model.select(self._mark_color_hex)
        self._refresh_font_slot()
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

    def _show_tool_bar_menu(self, slot_key: str | None, at: Point) -> None:
        """Right click on the bar: where it stands; on "Rückgängig" the last steps, since a click there acts at once."""
        if slot_key == UNDO_SLOT:
            self._tool_bar.open_drawer(slot_key)
            return
        items = [
            MenuItem("radio", f"Leiste {name.lower()}", lambda side=side: self._set_tool_bar_side(side), checked=side == self._tool_bar.side)
            for name, side in BAR_SIDES.items()
        ]
        self._tool_bar.close_drawer()
        show_context_menu(self._tool_bar, items, at)

    def _tool_bar_slots(self, *, with_tools: bool) -> tuple[ToolSlot, ...]:
        """Every place on the bar, from top to bottom; without tools those of the signs are there as well, but `_show_tools_on_bar` hides them."""
        paste = ToolSlot(PASTE_SLOT, "Einfügen", own_content=True)
        select = _select_slot(self._selection_commands_on_bar, with_tool=with_tools)
        return (*_rating_slots(), select, *_group_slots(), _color_slot(), self._font_slot(), *self._history_slots(), paste)

    def _show_tools_on_bar(self, shown: bool) -> None:
        """Offer the tools (Schritt 1) or hide them (Schritt 2: a click inserts a value there); everything else stays."""
        self._tool_bar_model.set_slots(self._tool_bar_slots(with_tools=shown))
        self._tool_bar_model.set_hidden((PASTE_SLOT,) if shown else (PASTE_SLOT, *TOOL_SLOT_KEYS))
        if shown:
            self._tool_bar_model.select(self._correction_tool.key)
        self._tool_bar.refresh()

    # -- what the bar shows ------------------------------------------------------

    def _tool_bar_face(self, key: str) -> TileFace:
        """The picture of an item or slot: signs in the current colour, colours as a spot."""
        if key in self._tool_bar_commands:
            face = self._tool_bar_commands[key].face
            return face() if callable(face) else face
        if key == FONT_SLOT:
            return self._font_slot_face()
        if key == SELECT_TOOL.key:  # also the key of its place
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
        """What a drawer holds besides its tiles: the last steps; what is selected; a field for the size; for texts the ready ones and whether they lie on a light background."""
        if slot_key == UNDO_SLOT:
            self._fill_history_drawer(area)
        if slot_key == FONT_SLOT:
            self._fill_font_drawer(area)
        if slot_key == SELECT_SLOT:
            info = widgets.Label(area, textvariable=self._correction_sync_info_var, style="Muted.TLabel")
            info.pack(anchor=ui.W, padx=4, pady=2)
            self._attach_hover_help(info, label=_SELECT_HELP)
        if slot_key == TEXT_SLOT:
            self._ready_text_rows = ButtonRows(area, empty="Texte dieser Klausur stehen hier bereit")
            self._ready_text_rows.pack(fill=ui.X, padx=4, pady=(2, 0))
            self._refresh_ready_texts()
            self._text_paper_box = Checkbox(
                area, text="Heller Hintergrund", variable=self._text_paper_var, on_select=self._on_text_paper_ticked
            )
            self._text_paper_box.pack(anchor=ui.W, padx=4, pady=2)
            self._attach_hover_help(self._text_paper_box, label="Text auf hellen Grund legen, damit er über Handschrift lesbar bleibt: neue Texte und die ausgewählten")
            self._refresh_text_paper_box()

    def _show_ready_texts(self, rows: ButtonRows, texts: list[str], use: Callable[[str], object]) -> None:
        """Put these texts into the list; ``use`` gets the clicked one."""
        chosen = self._correction_tool.content if self._correction_tool.kind is MarkKind.TEXT else ""
        labels = {text: one_line(text, _ROW_CHARS) for text in texts}
        rows.show(
            ButtonRow(label, lambda text=text: use(text), tooltip=text if label != text else "", marked=text == chosen)
            for text, label in labels.items()
        )

    def _refresh_ready_texts(self) -> None:
        """The drawer "Text" follows person, task and what was written, while it is open."""
        if self._ready_text_rows is not None and self._ready_text_rows.winfo_exists():
            texts = self._ready_texts(PINNED_ROWS) if self._tool_bar_model.pinned == TEXT_SLOT else self._ready_texts()
            self._show_ready_texts(self._ready_text_rows, texts, self._choose_ready_text)

    # -- choosing ----------------------------------------------------------------

    def _choose_ready_text(self, text: str) -> None:
        """From now on a click on a free spot sets this text."""
        self._tool_bar.close_drawer()
        self._choose_tool(text_tool(text))
        self._status_var.set(f"„{one_line(text, _ROW_CHARS)}“: Ein Klick auf die Seite setzt diesen Text")

    def _use_tool_bar_item(self, key: str) -> None:
        """A click on a tile of the bar or a drawer."""
        if key in self._tool_bar_commands:
            self._tool_bar_commands[key].run()
        elif key in MARK_COLORS.values():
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
        self._refresh_ready_texts()
        self._keep_tool_bar_memory()
        self._refresh_correction_cursor()

    def _show_mark_color(self, color_hex: str) -> None:
        """Use this colour for new marks and draw the signs on the bar in it."""
        self._mark_color_hex = color_hex
        self._tool_bar_model.select(color_hex)
        self._tool_bar.refresh()

    def _refresh_correction_cursor(self) -> None:
        """Text cursor or pencil over the page while a press there writes or draws (only Schritt 1 sets marks by click)."""
        tool = self._correction_tool
        sets_at_once = self._correction_in_results_step() or (tool.kind is MarkKind.TEXT and tool.content)
        cursor = "" if sets_at_once else _CURSORS.get(tool.kind, "")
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
