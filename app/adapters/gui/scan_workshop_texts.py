"""German key line of the Scan-Werkstatt, built from the bindings (Tk-free, unit-tested).

The keys are never written as text: every group names the intents whose
keys it shows, and the caller resolves them from the runtime registry
(`KeybindingRegistry.shortcut_for_intent`, the same source as menus and
tooltips). So the line always shows the keys that are really bound.
"""

from __future__ import annotations

from collections.abc import Callable

from app.adapters.gui.ui_intents import UiIntent
from bw_gui.contracts.key_spec import KeySpec
from bw_gui.shortcuts import humanize_key_group

SCAN_KEY_GROUPS: tuple[tuple[tuple[str, ...], str], ...] = (
    ((UiIntent.DETAIL_NAVIGATE_LEFT, UiIntent.DETAIL_NAVIGATE_RIGHT), "Person"),
    ((UiIntent.DETAIL_NAVIGATE_UP, UiIntent.DETAIL_NAVIGATE_DOWN), "Seite"),
    ((UiIntent.DETAIL_NAVIGATE_CTRL_UP, UiIntent.DETAIL_NAVIGATE_CTRL_DOWN), "umsortieren"),
    ((UiIntent.DETAIL_DELETE,), "löschen"),
    ((UiIntent.SCAN_ROTATE_CCW, UiIntent.SCAN_ROTATE_CW), "drehen"),
    ((UiIntent.SCAN_ROTATE_90_CCW, UiIntent.SCAN_ROTATE_90_CW), "90°"),
    ((UiIntent.SCAN_SHIFT_LEFT, UiIntent.SCAN_SHIFT_RIGHT, UiIntent.SCAN_SHIFT_UP, UiIntent.SCAN_SHIFT_DOWN), "verschieben"),
    ((UiIntent.CORRECTION_ZOOM_IN, UiIntent.CORRECTION_ZOOM_OUT, UiIntent.CORRECTION_ZOOM_RESET), "Zoom"),
)
"""Which intents' keys the line shows, in order, with their action word."""

_POINTER_HELP = "Mausrad: scrollen · Klick: Fadenkreuz"


def scan_key_help_text(shortcut_for_intent: Callable[[str], KeySpec | None]) -> str:
    """Key line, e.g. ``"Links/Rechts: Person · … · Strg++/-/0: Zoom · Mausrad: scrollen · Klick: Fadenkreuz"``.

    A group whose intents are all unbound is left out; mouse actions (no
    key binding) close the line as fixed text.
    """
    parts = []
    for intents, action in SCAN_KEY_GROUPS:
        keys = humanize_key_group([shortcut_for_intent(intent) for intent in intents])
        if keys:
            parts.append(f"{keys}: {action}")
    return " · ".join([*parts, _POINTER_HELP])
