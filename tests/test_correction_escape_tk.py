"""Escape in the correction ends one thing at a time (synthetic data, shared `korrektor_window`)."""

from __future__ import annotations

import pytest
from correction_mouse import CTRL, NO_KEYS, SHIFT, Mouse
from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from test_mark_grips_tk import _corner, _mark, _moved, _show, _undo_steps

from bw_gui.contracts.pointer import CancelReason
from bw_gui.testing.keys import press_key


def _abort(window) -> None:
    """Escape while the button is held, as ``bind_drag`` reports it."""
    window._on_correction_canvas_cancel(CancelReason.ESCAPE)


def _escape(window) -> None:
    """Escape without a drag and outside every input field."""
    window._correction_canvas.focus_set()
    window._on_escape(None)


def _look(window) -> list[dict]:
    """Every mark of the open exam as it would be saved."""
    return [mark.to_dict() for mark in window._current_exam.pdf_annotations]


@pytest.mark.parametrize(("start", "keys"), [("centre", NO_KEYS), ("centre", CTRL), ("corner", NO_KEYS)])
def test_escape_takes_back_a_running_drag_and_saves_nothing(correction, start, keys):  # noqa: F811
    window = correction
    mouse = _show(window, _mark())
    before, steps = _look(window), _undo_steps(window)
    place = _corner(window, 1, 1) if start == "corner" else window._mark_layer.box("m").to_page(0, 0)

    mouse.press(place, keys)
    mouse.move(_moved(place, 30, 25), keys)
    assert _look(window) != before
    _abort(window)
    assert _look(window) == before and window._correction_mode_active and window._mark_gesture is None
    assert _undo_steps(window) == steps


def test_the_real_escape_key_reaches_the_drag_first(correction):  # noqa: F811
    window = correction
    _show(window, _mark())
    before, canvas = _look(window), window._correction_canvas
    canvas.yview_moveto(0.0)
    x, y = map(round, window._mark_layer.box("m").to_page(0, 0))
    canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    canvas.event_generate("<B1-Motion>", x=x + 40, y=y + 30)
    assert _look(window) != before
    press_key(window.root, "Escape")
    canvas.event_generate("<B1-Motion>", x=x + 80, y=y + 60)
    canvas.event_generate("<ButtonRelease-1>", x=x + 80, y=y + 60)
    assert _look(window) == before and window._mark_selection.ids == ("m",)


def test_escape_ends_a_stroke_and_a_selection_rectangle(correction):  # noqa: F811
    window = correction
    mouse = _show(window, _mark())
    window._set_correction_marker_tool("ink")
    window._mark_selection.clear()
    window._render_correction_annotations()
    items = len(window._correction_canvas.find_all())
    mouse.press((60, 60))
    mouse.move((90, 95))
    _abort(window)
    assert len(_look(window)) == 1 and len(window._correction_canvas.find_all()) == items

    window._mark_selection.select("m")
    mouse.press((5, 25), SHIFT)
    mouse.move((40, 60), SHIFT)
    _abort(window)
    assert window._mark_selection.ids == ("m",)


def test_escape_deselects_then_ends_the_preview_then_leaves(correction):  # noqa: F811
    window = correction
    _show(window, _mark())
    _escape(window)
    assert window._mark_selection.ids == () and window._correction_mode_active

    window._supersymbol_filter_active = True
    _escape(window)
    assert not window._supersymbol_filter_active and window._correction_mode_active

    _escape(window)
    assert not window._correction_mode_active
