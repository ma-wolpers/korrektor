"""What the menu "Hilfe → Tastenkürzel" says about each key of the main window (no Tk).

Every binding brings its `KeyHelp` along (`_bind_runtime_shortcut(explains=...)`), so there is no
second list of keys. A key that means something else in another view has one for each of them.
bw-gui's shortcut overview makes the lines.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from bw_gui.contracts.keybinding import KeyBindingDefinition
from bw_gui.shortcuts import OverviewEntry, iter_overview_lines

EVERYWHERE = "Überall"
SCAN_WORKSHOP = "Scan-Werkstatt"
ZUSCHNITT = "Zuschnitt"
CORRECTION = "Korrektur"
CORRECTION_TOOLS = "Korrektur: Werkzeuge"
AREAS = (EVERYWHERE, SCAN_WORKSHOP, ZUSCHNITT, CORRECTION, CORRECTION_TOOLS)
"""Where a key works, in the order of the menu."""


@dataclass(frozen=True)
class KeyHelp:
    """One meaning of a key.

    Attributes:
        area: One of `AREAS`.
        label: What it does, without naming the key. Only the first key of a group has one.
        group: Keys of one area with the same group share a line ("Links/Rechts").
    """

    area: str
    label: str = ""
    group: str = ""


def key_help_lines(bindings: Iterable[KeyBindingDefinition], explains: Mapping[str, tuple[KeyHelp, ...]]) -> dict[str, list[str]]:
    """The lines of each area.

    Args:
        bindings: All bindings, in the order they are to be listed.
        explains: Their meanings by ``binding_id``.

    Raises:
        KeyError: A binding explains nothing or names an unknown area.
        ValueError: A group has no label or more than one (`iter_overview_lines`).
    """
    entries: dict[str, list[OverviewEntry]] = {area: [] for area in AREAS}
    for binding in bindings:
        for meaning in explains[binding.binding_id]:
            entries[meaning.area].append(OverviewEntry(meaning.group or binding.binding_id, (binding.primary_key,), meaning.label))
    return {area: list(iter_overview_lines(rows)) for area, rows in entries.items()}
