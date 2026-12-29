"""Grips of the selected mark and drawing lines, through the canvas' real press, drag and release handlers.

Tk rounds mouse positions to whole pixels; that is why sizes and angles are compared with a tolerance.
"""

from __future__ import annotations

import math

import pytest
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)

from korrektor.core.domain.mark_geometry import LineExtent
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts import KeyModifiers
from bw_gui.contracts.oriented_box import Grip, GripKind

NO_KEYS = KeyModifiers()
SHIFT = KeyModifiers(shift=True)
CORNERS = [Grip(GripKind.SCALE, h, v) for v in (-1, 1) for h in (-1, 1)]


class _Mouse:
    """A press, drag and release on the correction canvas, in canvas coordinates."""

    def __init__(self, window) -> None:
        self.window = window

    def _event(self, place, keys):
        canvas = self.window._correction_canvas
        x, y = place[0] - canvas.canvasx(0), place[1] - canvas.canvasy(0)
        return type("Event", (), {"x": x, "y": y, "start_modifiers": keys, "modifiers": keys})()

    def press(self, place, keys=NO_KEYS) -> None:
        self.window._on_correction_canvas_press(self._event(place, keys))

    def move(self, place, keys=NO_KEYS) -> None:
        self.window._on_correction_canvas_drag(self._event(place, keys))

    def release(self, place, keys=NO_KEYS) -> None:
        self.window._on_correction_canvas_release(self._event(place, keys))

    def drag(self, start, *way, keys=NO_KEYS) -> None:
        """One whole gesture over all places of ``way``."""
        self.press(start, keys)
        for place in way:
            self.move(place, keys)
        self.release(way[-1] if way else start, keys)


def _mark(name: str = "m", content: str = "✓", kind: str = "symbol", **fields) -> PdfAnnotation:
    """A mark of Anna in the first region, far from its edges."""
    values = {"task_code": "1A", "region_id": "sup", "font_size": 20.0} | fields
    return PdfAnnotation(name, "Anna.pdf", 1, kind, content, "#d62828", 220, 170, **values)


def _show(window, *marks: PdfAnnotation, selected: str = "m") -> _Mouse:
    """Put ``marks`` on the page and select one."""
    _add_marks(window, *marks)
    window._mark_selection.select(selected)
    window._render_correction_annotations()
    return _Mouse(window)


def _corner(window, h: int, v: int, name: str = "m") -> tuple[float, float]:
    """A corner (or end) of the mark's box on the canvas."""
    return window._mark_layer.box(name).point(h, v)


def _undo_steps(window) -> int:
    return len(window.deps.undo_history._undo_stack)


def _moved(place, dx: float, dy: float) -> tuple[float, float]:
    return place[0] + dx, place[1] + dy


@pytest.mark.parametrize("grip", CORNERS)
@pytest.mark.parametrize("angle", [0.0, 37.0])
def test_a_corner_scales_the_mark_and_the_opposite_corner_stays(correction, grip, angle):
    window = correction
    mouse = _show(window, _mark(rotation_deg=angle))
    fixed = _corner(window, -grip.h, -grip.v)
    box = window._mark_layer.box("m")
    way = box.to_page(grip.h * box.width, grip.v * box.height)  # one more diagonal: twice as large
    steps = _undo_steps(window)

    mouse.drag(window._mark_frame.places[grip], _moved(window._mark_frame.places[grip], 3, 2), _moved(window._mark_frame.places[grip], way[0] - box.cx, way[1] - box.cy))

    saved = _saved_mark(window, "m")
    assert saved.font_size == pytest.approx(40.0, abs=0.5)
    assert _corner(window, -grip.h, -grip.v) == pytest.approx(fixed, abs=2.0)
    assert saved.rotation_deg == angle
    assert _undo_steps(window) == steps + 1


def test_the_size_stops_at_its_limits(correction):
    window = correction
    mouse = _show(window, _mark())
    grip = window._mark_frame.places[Grip(GripKind.SCALE, 1, 1)]
    mouse.drag(grip, _moved(grip, 2000, 2000))
    assert _saved_mark(window, "m").font_size == 96.0
    grip = window._mark_frame.places[Grip(GripKind.SCALE, 1, 1)]
    mouse.drag(grip, _moved(grip, -4000, -4000))
    assert _saved_mark(window, "m").font_size == 8.0


def test_the_turning_point_snaps_to_15_degrees_and_turns_freely_with_shift(correction):
    window = correction
    mouse = _show(window, _mark())
    box = window._mark_layer.box("m")

    def around(angle: float) -> tuple[float, float]:
        """A point ``angle`` degrees counter-clockwise from straight above the mark."""
        return box.cx - 80 * math.sin(math.radians(angle)), box.cy - 80 * math.cos(math.radians(angle))

    knob = window._mark_frame.places[Grip(GripKind.ROTATE)]
    assert knob[1] < box.cy
    mouse.drag(knob, around(37.0))
    assert _saved_mark(window, "m").rotation_deg == 30.0
    mouse.drag(window._mark_frame.places[Grip(GripKind.ROTATE)], around(37.0), keys=SHIFT)
    assert _saved_mark(window, "m").rotation_deg == pytest.approx(37.0, abs=0.7)


def test_a_mirror_arrow_mirrors_at_once_and_comments_have_none(correction):
    window = correction
    mouse = _show(window, _mark(content="sym:arrow_curved"), _mark("t", "Gut", "text"))
    mouse.drag(window._mark_frame.places[Grip(GripKind.FLIP_HORIZONTAL)])
    assert _saved_mark(window, "m").mirrored is True
    window._mark_selection.select("t")
    window._render_correction_annotations()
    assert {grip.kind for grip in window._mark_frame.places} == {GripKind.SCALE, GripKind.ROTATE}


def test_an_end_of_a_line_changes_length_and_angle_but_not_the_thickness(correction):
    window = correction
    mouse = _show(window, _mark(content="sym:strike", geometry=LineExtent(60.0)))
    assert {grip.kind for grip in window._mark_frame.places} == {GripKind.END}
    scale = window._correction_segments[0].scale
    left, right = _corner(window, -1, 0), _corner(window, 1, 0)

    mouse.drag(right, _moved(right, 40 * scale, 100 * scale))

    saved = _saved_mark(window, "m")
    assert saved.geometry.length_pt == pytest.approx(math.hypot(100, 100), abs=1.0)
    assert saved.rotation_deg == pytest.approx(315.0, abs=1.0)
    assert saved.font_size == 20.0
    assert _corner(window, -1, 0) == pytest.approx(left, abs=1.0)


def test_a_plus_keeps_the_length_of_a_line(correction):
    window = correction
    _show(window, _mark(content="sym:wavy", geometry=LineExtent(60.0)))
    window._resize_selected_correction_annotation(6.0)
    saved = _saved_mark(window, "m")
    assert (saved.font_size, saved.geometry) == (26.0, LineExtent(60.0))


@pytest.mark.parametrize(("keys", "angle"), [(NO_KEYS, 0.0), (SHIFT, 358.0)])
def test_a_line_is_drawn_from_a_to_b_and_snaps_only_when_almost_level(correction, keys, angle):
    window = correction
    window._set_correction_marker_tool("wavy")
    mouse, scale = _Mouse(window), window._correction_segments[0].scale
    start = (100.0, 100.0)
    end = _moved(start, 100 * scale, 100 * scale * math.tan(math.radians(2)))
    steps = _undo_steps(window)

    mouse.drag(start, _moved(start, 30, 1), end, keys=keys)

    mark = window._current_exam.pdf_annotations[-1]
    assert (mark.content, mark.region_id, mark.task_code) == ("sym:wavy", "sup", "1A")
    assert mark.geometry.length_pt == pytest.approx(100.0, abs=0.5)
    assert mark.rotation_deg == (angle if keys is NO_KEYS else pytest.approx(angle, abs=0.4))
    assert _corner(window, -1, 0, mark.annotation_id) == pytest.approx(start, abs=1.0)
    assert _undo_steps(window) == steps + 1
    assert _saved_mark(window, mark.annotation_id).geometry == mark.geometry

    assert window._controller.undo()
    repository = window.deps.exam_repository
    assert repository.load_exam(repository.exam_file_for_id("exam-segments")).pdf_annotations == []


def test_a_slanted_line_follows_the_pointer_exactly(correction):
    window = correction
    window._set_correction_marker_tool("strike")
    start, scale = (150.0, 200.0), window._correction_segments[0].scale
    _Mouse(window).drag(start, _moved(start, 60 * scale, -20 * scale))
    mark = window._current_exam.pdf_annotations[-1]
    assert mark.rotation_deg == pytest.approx(math.degrees(math.atan2(20, 60)), abs=0.4)


def test_a_click_with_a_line_tool_sets_the_standard_line_around_the_click(correction):
    window = correction
    window._set_correction_marker_tool("strike")
    mouse = _Mouse(window)
    mouse.press((150.0, 120.0))
    assert window._current_exam.pdf_annotations == []
    mouse.move((152.0, 121.0))
    mouse.release((152.0, 121.0))
    (mark,) = window._current_exam.pdf_annotations
    assert mark.rotation_deg == 20.56
    assert mark.geometry.length_pt == pytest.approx(2.136 * mark.font_size * 4 / 3, abs=0.01)
    assert window._mark_layer.box(mark.annotation_id).cx == pytest.approx(150.0, abs=0.5)


def test_a_line_that_lost_the_mouse_before_moving_is_not_set(correction):
    window = correction
    window._set_correction_marker_tool("strike")
    _Mouse(window).press((150.0, 120.0))
    window._on_correction_canvas_release(None)
    assert window._current_exam.pdf_annotations == [] and window._mark_gesture is None


def test_size_and_length_hold_for_the_whole_group_and_everyone_moves_along(correction):
    window = correction
    group = {"sync_group_id": "g"}
    other = PdfAnnotation("ben", "Ben.pdf", 1, "symbol", "sym:strike", "#d62828", 220, 170, task_code="1A", region_id="sup", font_size=20.0, geometry=LineExtent(60.0), **group)
    mouse = _show(window, _mark(content="sym:strike", geometry=LineExtent(60.0), **group), other)
    right = _corner(window, 1, 0)
    mouse.drag(right, _moved(right, 50, 60))
    mine, theirs = _saved_mark(window, "m"), _saved_mark(window, "ben")
    assert (mine.geometry, mine.rotation_deg, mine.x, mine.y) == (theirs.geometry, theirs.rotation_deg, theirs.x, theirs.y)
    assert mine.geometry != LineExtent(60.0)


def test_a_click_on_a_grip_changes_and_saves_nothing(correction):
    window = correction
    mouse = _show(window, _mark())
    steps, before = _undo_steps(window), window._current_exam.to_dict()
    grip = window._mark_frame.places[Grip(GripKind.SCALE, 1, 1)]
    mouse.drag(grip, grip)
    assert _undo_steps(window) == steps and window._current_exam.to_dict() == before


def test_a_failed_save_puts_the_mark_back(correction, monkeypatch):
    from korrektor.adapters.gui import dialog_services

    window = correction
    mouse = _show(window, _mark())
    monkeypatch.setattr(dialog_services.messagebox, "showerror", lambda *a, **k: None)
    monkeypatch.setattr(window.deps.exam_repository, "save_exam", lambda _exam: (_ for _ in ()).throw(OSError("voll")))
    grip = window._mark_frame.places[Grip(GripKind.SCALE, 1, 1)]
    mouse.drag(grip, _moved(grip, 60, 60))
    assert window._annotation_by_id("m").font_size == 20.0
    assert window._mark_layer.box("m").width < 60


def test_leaving_the_correction_while_dragging_saves_what_is_shown(correction):
    window = correction
    mouse = _show(window, _mark())
    grip = window._mark_frame.places[Grip(GripKind.SCALE, 1, 1)]
    mouse.press(grip)
    mouse.move(_moved(grip, 60, 60))
    size = window._annotation_by_id("m").font_size
    window._stop_correction_mode(silent=True)
    assert size > 20.0 and _saved_mark(window, "m").font_size == size
