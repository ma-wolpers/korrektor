"""German texts of the Scan-Werkstatt: key line (built from the bindings) and page-list rows (Tk-free, unit-tested).

The keys are never written as text: every group names the intents whose
keys it shows, and the caller resolves them from the runtime registry
(`KeybindingRegistry.shortcut_for_intent`, the same source as menus and
tooltips). So the line always shows the keys that are really bound.
"""

from __future__ import annotations

from collections.abc import Callable

from app.adapters.gui.ui_intents import UiIntent
from app.core.domain.scan_page_order import NOTE_BLANK
from app.infrastructure.pdf.page_editing import PageEdit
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


POINTS_PER_CM = 72.0 / 2.54

PAGE_LIST_COLUMNS: tuple[tuple[str, str, int], ...] = (
    ("pos", "Pos.", 36),
    ("orig", "Orig.", 44),
    ("slot", "GS", 32),
    ("rot", "Drehung", 56),
    ("shift", "Versch. cm", 70),
    ("status", "Status", 110),
)
"""Page list of the Scan-Werkstatt: column id, heading, width (``GS`` = Grundseite of the Auto-Korrektur)."""


def format_cm(points: float) -> str:
    """Shift in points -> field text in cm with decimal comma ("0,5", "12,25", "0")."""
    return f"{round(points / POINTS_PER_CM, 2) + 0.0:g}".replace(".", ",")


def page_row(position: int, original: int, edit: PageEdit, slot: int | None, note: str) -> tuple[object, ...]:
    """Values of one page-list row, in `PAGE_LIST_COLUMNS` order.

    Status joins the pending state ("gelöscht"/"geändert") and the
    Auto-Korrektur hint ("unsicher", "keine Grundseite", ...), e.g.
    "geändert · unsicher"; a white page's "leer" is already said by "gelöscht".
    """
    state = "gelöscht" if edit.deleted else ("geändert" if edit.rotation_deg or edit.is_shifted else "")
    hint = "" if edit.deleted and note == NOTE_BLANK else note
    shift = f"{edit.offset_x_pt / POINTS_PER_CM:+.1f}/{edit.offset_y_pt / POINTS_PER_CM:+.1f}" if edit.is_shifted else ""
    status = " · ".join(part for part in (state, hint) if part)
    return (position, original, "" if slot is None else slot, f"{edit.rotation_deg:g}°", shift, status)
