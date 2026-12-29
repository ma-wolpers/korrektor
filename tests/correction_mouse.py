"""A mouse for tests of the correction canvas: goes through the window's real press, drag and release handlers."""

from __future__ import annotations

from bw_gui.contracts import KeyModifiers

NO_KEYS = KeyModifiers()
SHIFT = KeyModifiers(shift=True)
CTRL = KeyModifiers(control=True)
ALT = KeyModifiers(alt=True)


class Mouse:
    """Press, move, release and double click at places given in canvas coordinates."""

    def __init__(self, window) -> None:
        """Use the correction canvas of ``window``."""
        self.window = window

    def _event(self, place, keys):
        """What the handlers read of a ``DragEvent``."""
        canvas = self.window._correction_canvas
        x, y = place[0] - canvas.canvasx(0), place[1] - canvas.canvasy(0)
        return type("Event", (), {"x": x, "y": y, "start_modifiers": keys, "modifiers": keys})()

    def press(self, place, keys=NO_KEYS) -> None:
        """Button down."""
        self.window._on_correction_canvas_press(self._event(place, keys))

    def move(self, place, keys=NO_KEYS) -> None:
        """Move with the button held."""
        self.window._on_correction_canvas_drag(self._event(place, keys))

    def release(self, place, keys=NO_KEYS) -> None:
        """Button up."""
        self.window._on_correction_canvas_release(self._event(place, keys))

    def drag(self, start, *way, keys=NO_KEYS) -> None:
        """One whole gesture over all places of ``way`` (none: a click)."""
        self.press(start, keys)
        for place in way:
            self.move(place, keys)
        self.release(way[-1] if way else start, keys)

    click = drag

    def double_click(self, place) -> None:
        """A click, then the second press as ``bind_drag`` reports it."""
        self.click(place)
        if self.window._on_correction_canvas_double(self._event(place, NO_KEYS)) is None:
            self.click(place)
