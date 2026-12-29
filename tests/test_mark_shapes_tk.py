"""Drawing and changing frames, circles, highlighters and brackets on the correction canvas (real handlers)."""

from __future__ import annotations

import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)

from korrektor.core.domain.mark_geometry import BoxExtent
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.oriented_box import Grip, GripKind


def _mark(name: str, content: str, x: float = 220.0, y: float = 170.0, **fields) -> PdfAnnotation:
    values = {"task_code": "1A", "region_id": "sup", "font_size": 20.0} | fields
    return PdfAnnotation(name, "Anna.pdf", 1, "symbol", content, "#d62828", x, y, **values)


def _show(window, *marks: PdfAnnotation, selected: str | None = None) -> Mouse:
    _add_marks(window, *marks)
    if selected:
        window._mark_selection.select(selected)
    window._render_correction_annotations()
    return Mouse(window)


@pytest.mark.parametrize("key", ["frame", "circle", "highlight"])
@pytest.mark.parametrize(("dx", "dy"), [(90, 40), (-90, 40), (90, -40), (-90, -40)])
def test_a_shape_is_drawn_from_corner_to_corner_in_every_direction(correction, key, dx, dy):
    window = correction
    window._set_correction_marker_tool(key)
    scale, start = window._correction_segments[0].scale, (260.0, 160.0)
    end = (start[0] + dx * scale, start[1] + dy * scale)
    steps = len(window.deps.undo_history._undo_stack)

    Mouse(window).drag(start, (start[0] - dx, start[1] + dy), end)

    (mark,) = window._current_exam.pdf_annotations
    assert (mark.geometry.width_pt, mark.geometry.height_pt) == pytest.approx((90, 40), abs=1.0)
    left, top, right, bottom = window._mark_layer.box(mark.annotation_id).bounds()
    assert (left, top) == pytest.approx((min(start[0], end[0]), min(start[1], end[1])), abs=1.0)
    assert (right, bottom) == pytest.approx((max(start[0], end[0]), max(start[1], end[1])), abs=1.0)
    assert len(window.deps.undo_history._undo_stack) == steps + 1
    assert _saved_mark(window, mark.annotation_id).geometry == mark.geometry


def test_a_click_sets_the_standard_shape(correction):
    window = correction
    window._set_correction_marker_tool("frame")
    Mouse(window).click((200.0, 150.0))
    (mark,) = window._current_exam.pdf_annotations
    em = mark.font_size * 4 / 3
    assert (mark.geometry.width_pt, mark.geometry.height_pt) == pytest.approx((4 * em, 1.6 * em))


def test_a_tick_can_be_set_inside_a_frame_which_is_grabbed_at_its_rim(correction):
    window = correction
    mouse = _show(window, _mark("frame", "sym:frame", geometry=BoxExtent(160.0, 80.0)))
    box = window._mark_layer.box("frame")
    window._set_correction_marker_tool("check")
    mouse.click((box.cx, box.cy))
    assert [mark.content for mark in window._current_exam.pdf_annotations] == ["sym:frame", "✓"]
    rim = box.point(1, 0.3)
    mouse.drag(rim, (rim[0] + 20, rim[1] + 10))
    assert window._mark_selection.single == "frame" and _saved_mark(window, "frame").x > 220.0


def test_edges_and_corners_change_width_and_height_but_not_the_line(correction):
    window = correction
    mouse = _show(window, _mark("m", "sym:circle", geometry=BoxExtent(100.0, 60.0), rotation_deg=30.0), selected="m")
    scale = window._correction_segments[0].scale
    assert {grip.kind for grip in window._mark_frame.places} == {GripKind.STRETCH, GripKind.ROTATE}
    fixed = window._mark_layer.box("m").point(-1, 0)
    edge = Grip(GripKind.STRETCH, 1, 0)
    start = window._mark_frame.places[edge]
    way = window._mark_layer.box("m").to_page(30 * scale, 0)
    middle = window._mark_layer.box("m").to_page(0, 0)
    mouse.drag(start, (start[0] + way[0] - middle[0], start[1] + way[1] - middle[1]))
    saved = _saved_mark(window, "m")
    assert (saved.geometry.width_pt, saved.geometry.height_pt) == pytest.approx((130.0, 60.0), abs=1.0)
    assert (saved.font_size, saved.rotation_deg) == (20.0, 30.0)
    assert window._mark_layer.box("m").point(-1, 0) == pytest.approx(fixed, abs=1.5)


def test_a_bracket_drawn_downwards_opens_to_the_right(correction):
    window = correction
    window._set_correction_marker_tool("bracket")
    scale = window._correction_segments[0].scale
    Mouse(window).drag((60.0, 80.0), (60.0, 120.0), (60.0, 80.0 + 90 * scale))
    (mark,) = window._current_exam.pdf_annotations
    assert mark.rotation_deg == 270.0 and mark.geometry.length_pt == pytest.approx(90.0, abs=1.0)


def test_a_highlighter_stays_below_and_shows_the_writing_of_the_page(correction):
    window = correction
    area = BoxExtent(150.0, 60.0)
    _show(window, _mark("tick", "✓"), _mark("a", "sym:highlight", geometry=area), _mark("b", "sym:highlight", x=260.0, geometry=area), selected="a")
    layer = window._mark_layer
    assert list(layer.items) == ["b", "a", "tick"]  # the selected one before the other highlighter, below the tick
    stacking = [item for item in window._correction_canvas.find_all() if item in layer.items.values()]
    assert stacking == list(layer.items.values())

    upper, lower = layer._shown["a"].blend, layer._shown["b"].blend
    overlap = (int(lower.area[0] - upper.area[0]) + 40, 20)
    alone = upper.drawn.getpixel(overlap)
    assert upper.laid.getpixel(overlap)[1] < alone[1]  # both tints multiply
    window._mark_selection.select("b")
    mouse = Mouse(window)
    rim = layer.box("b").point(1, 0)
    mouse.drag(rim, (rim[0] + 5, rim[1]), (rim[0], rim[1] + 200))
    assert layer._shown["a"].blend.laid.getpixel(overlap)[1] == pytest.approx(alone[1], abs=1)  # moved away: single again


def test_a_plus_says_that_a_highlighter_has_no_thickness(correction):
    window = correction
    _show(window, _mark("m", "sym:highlight"), selected="m")
    steps = len(window.deps.undo_history._undo_stack)
    window._resize_selected_correction_annotation(2.0)
    assert len(window.deps.undo_history._undo_stack) == steps and "Textmarker" in window._status_var.get()
