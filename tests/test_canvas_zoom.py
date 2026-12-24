"""Shared zoom/wheel mechanics of the page canvases (Korrekturmodus, Scan-Werkstatt, Zuschnitt) - no Tk needed."""

from __future__ import annotations

from types import SimpleNamespace

from korrektor.adapters.gui.canvas_zoom import ZOOM_MAX_PERCENT, ZOOM_MIN_PERCENT, ZOOM_STEP_PERCENT, handle_canvas_wheel, stepped_zoom_percent
from bw_gui.contracts import KeyModifiers
from bw_gui.contracts.events import EventResult
from bw_gui.contracts.pointer import Axis


class _Canvas:
    def __init__(self):
        self.calls = []

    def xview_scroll(self, steps, what):
        self.calls.append(("x", steps, what))

    def yview_scroll(self, steps, what):
        self.calls.append(("y", steps, what))


def _wheel(steps, axis=Axis.VERTICAL, **modifiers):
    return SimpleNamespace(whole_steps=steps, axis=axis, modifiers=KeyModifiers(**modifiers))


def test_stepped_zoom_is_clamped_to_the_shared_range():
    assert stepped_zoom_percent(100, ZOOM_STEP_PERCENT) == 100 + ZOOM_STEP_PERCENT
    assert stepped_zoom_percent(ZOOM_MAX_PERCENT, ZOOM_STEP_PERCENT) == ZOOM_MAX_PERCENT
    assert stepped_zoom_percent(ZOOM_MIN_PERCENT, -ZOOM_STEP_PERCENT) == ZOOM_MIN_PERCENT


def test_ctrl_wheel_zooms_per_notch_and_plain_shift_or_tilt_wheel_scrolls():
    canvas, zooms = _Canvas(), []
    assert handle_canvas_wheel(canvas, _wheel(-2, control=True), zooms.append) is EventResult.HANDLED
    assert zooms == [ZOOM_STEP_PERCENT, ZOOM_STEP_PERCENT] and canvas.calls == []  # wheel up = zoom in

    handle_canvas_wheel(canvas, _wheel(3), zooms.append)
    handle_canvas_wheel(canvas, _wheel(-1, shift=True), zooms.append)
    handle_canvas_wheel(canvas, _wheel(2, axis=Axis.HORIZONTAL), zooms.append)  # real horizontal tilt (not on Windows Tk)
    handle_canvas_wheel(canvas, _wheel(0, control=True), zooms.append)
    assert canvas.calls == [("y", 3, "units"), ("x", -1, "units"), ("x", 2, "units")] and len(zooms) == 2


def test_without_zoom_ctrl_wheel_just_scrolls():
    canvas = _Canvas()
    assert handle_canvas_wheel(canvas, _wheel(1, control=True)) is EventResult.HANDLED
    assert canvas.calls == [("y", 1, "units")]
