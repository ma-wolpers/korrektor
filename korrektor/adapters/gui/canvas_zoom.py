"""Zoom and wheel mechanics shared by the page canvases (Korrekturmodus, Scan-Werkstatt, Zuschnitt).

One source for the zoom range, the step of one key press / wheel notch, the
text of the level and the wheel behaviour (Strg+Rad zooms, Shift+Rad scrolls
sideways, the plain wheel scrolls vertically), so every page canvas zooms and
scrolls the same way. What 100 % means is up to each view (Korrekturmodus: the
page fills the width of the canvas; Zuschnitt: a fixed page width;
Scan-Werkstatt: the whole page fitted into the canvas).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from bw_gui.contracts import NO_MODIFIERS, KeyModifiers
from bw_gui.contracts.events import EventResult
from bw_gui.contracts.pointer import Axis, wheel_axis

ZOOM_MIN_PERCENT = 10
ZOOM_MAX_PERCENT = 240
ZOOM_STEP_PERCENT = 10


def stepped_zoom_percent(current: int, delta: int) -> int:
    """``current + delta`` clamped to the shared zoom range."""
    return max(ZOOM_MIN_PERCENT, min(ZOOM_MAX_PERCENT, current + delta))


def zoom_text(percent: int) -> str:
    """The zoom level as shown between the zoom buttons."""
    return f"{percent}\u00a0%"


def center_canvas_on(canvas: Any, x: float, y: float, content_size: tuple[float, float]) -> None:
    """Scroll ``canvas`` so that canvas point ``(x, y)`` sits in its middle (Tk clamps at the scroll-region edges).

    Args:
        canvas: The page canvas; its scroll region starts at ``(0, 0)``.
        x, y: The point in canvas coordinates.
        content_size: Width and height of the scroll region.
    """
    width, height = content_size
    canvas.xview_moveto(max(0.0, (x - canvas.winfo_width() / 2) / max(width, 1.0)))
    canvas.yview_moveto(max(0.0, (y - canvas.winfo_height() / 2) / max(height, 1.0)))


def handle_canvas_wheel(canvas: Any, event: Any, change_zoom: Callable[[int], None]) -> EventResult:
    """Wheel over a page canvas (``WheelEvent``): scroll along `wheel_axis` (Shift = sideways), Strg zooms.

    Strg+wheel calls ``change_zoom(delta)`` once per notch. Works in whole notches (``whole_steps``;
    positive = towards the content end / zoom out). Unknown modifier state
    scrolls normally (the harmless case). Always ``HANDLED`` - the caller
    decides beforehand whether its view is active.
    """
    steps = event.whole_steps
    if steps == 0:
        return EventResult.HANDLED
    modifiers = event.modifiers if isinstance(event.modifiers, KeyModifiers) else NO_MODIFIERS
    if modifiers.control:
        for _ in range(abs(steps)):
            change_zoom(-ZOOM_STEP_PERCENT if steps > 0 else ZOOM_STEP_PERCENT)
    elif wheel_axis(event) is Axis.HORIZONTAL:
        canvas.xview_scroll(steps, "units")
    else:
        canvas.yview_scroll(steps, "units")
    return EventResult.HANDLED
