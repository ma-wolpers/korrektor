"""Zoom and wheel mechanics shared by the zoomable page canvases (Korrekturmodus, Scan-Werkstatt).

One source for the zoom range, the step of one key press / wheel notch and
the wheel behaviour (Strg+Rad zooms, Shift+Rad scrolls sideways, the plain
wheel scrolls vertically), so both views zoom and scroll the same way. What
100 % means is up to each view (Korrekturmodus: its base scale; Scan-
Werkstatt: the whole page fitted into the canvas).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bw_libs.shared_gui_core import ensure_bw_gui_on_path

ensure_bw_gui_on_path()
from bw_gui.contracts import NO_MODIFIERS, KeyModifiers
from bw_gui.contracts.events import EventResult

ZOOM_MIN_PERCENT = 10
ZOOM_MAX_PERCENT = 240
ZOOM_STEP_PERCENT = 10


def stepped_zoom_percent(current: int, delta: int) -> int:
    """``current + delta`` clamped to the shared zoom range."""
    return max(ZOOM_MIN_PERCENT, min(ZOOM_MAX_PERCENT, current + delta))


def handle_zoom_wheel(canvas: Any, event: Any, change_zoom: Callable[[int], None]) -> EventResult:
    """Wheel over a zoomable canvas (``WheelEvent``): Strg zooms via ``change_zoom(delta)``, Shift scrolls sideways.

    Works in whole notches (``whole_steps``; positive = towards the content
    end / zoom out). Unknown modifier state scrolls normally (the harmless
    case). Always ``HANDLED`` - the caller decides beforehand whether its
    view is active.
    """
    steps = event.whole_steps
    if steps == 0:
        return EventResult.HANDLED
    modifiers = event.modifiers if isinstance(event.modifiers, KeyModifiers) else NO_MODIFIERS
    if modifiers.control:
        for _ in range(abs(steps)):
            change_zoom(-ZOOM_STEP_PERCENT if steps > 0 else ZOOM_STEP_PERCENT)
    elif modifiers.shift:
        canvas.xview_scroll(steps, "units")
    else:
        canvas.yview_scroll(steps, "units")
    return EventResult.HANDLED
