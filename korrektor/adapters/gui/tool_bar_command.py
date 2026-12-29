"""One command on the tool bar of the correction: how it looks and what it does."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from bw_gui.contracts.tool_bar import ToolItem
from bw_gui.widgets import TileFace


@dataclass(frozen=True)
class ToolBarCommand:
    """An item of the bar with what a click on it does.

    Attributes:
        item: Key, name and kind for the bar's model.
        face: Its picture, or what draws it if it changes with the colour of the marks.
        run: What a click does.
        for_one_mark: It works on exactly one selected mark, not on several.
    """

    item: ToolItem
    face: TileFace | Callable[[], TileFace]
    run: Callable[[], object]
    for_one_mark: bool = False
