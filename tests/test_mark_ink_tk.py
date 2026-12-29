"""The pen on the correction canvas (real handlers): drawing, writing over marks, selecting, changing."""

from __future__ import annotations

import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)

from korrektor.core.domain.mark_geometry import InkPath
from korrektor.core.domain.models import PdfAnnotation

from bw_gui.contracts.oriented_box import Grip, GripKind


def _pen(window, *marks: PdfAnnotation) -> Mouse:
    """The pen in hand, with these marks on the page."""
    _add_marks(window, *marks)
    window._set_correction_marker_tool("ink")
    window._mark_selection.clear()
    window._render_correction_annotations()
    return Mouse(window)


def _mark(name: str, kind: str, content: str = "", **fields) -> PdfAnnotation:
    return PdfAnnotation(name, "Anna.pdf", 1, kind, content, "#d62828", 220.0, 170.0, **{"task_code": "1A", "region_id": "sup", **fields})


def _steps(window) -> int:
    return len(window.deps.undo_history._undo_stack)


def _marks(window) -> list[PdfAnnotation]:
    return window._current_exam.pdf_annotations


def test_a_stroke_follows_the_pointer_and_is_one_undo_step(correction):
    window = correction
    mouse, steps = _pen(window), _steps(window)
    items = set(window._correction_canvas.find_all())
    mouse.press((120.0, 100.0))
    mouse.move((180.0, 100.0))
    mouse.move((180.0, 140.0))
    assert _marks(window) == [] and len(set(window._correction_canvas.find_all()) - items) == 1  # only a line on the canvas
    line = window._mark_gesture.item
    mouse.release((180.0, 140.0))

    (mark,) = _marks(window)
    scale = window._correction_segments[0].scale
    assert mark.annotation_type == "ink" and mark.geometry.size_pt == pytest.approx((60 / scale, 40 / scale), abs=0.05)
    assert window._mark_layer.box(mark.annotation_id).bounds() == pytest.approx((120, 100, 180, 140), abs=0.6)
    assert _steps(window) == steps + 1 and _saved_mark(window, mark.annotation_id).geometry == mark.geometry
    assert line not in window._correction_canvas.find_all()
    assert window._mark_selection.ids == () and not window._mark_frame.visible


def test_the_next_stroke_may_begin_on_the_last_one_or_on_a_tick(correction):
    window = correction
    mouse = _pen(window, _mark("tick", "symbol", "✓"))
    box = window._mark_layer.box("tick")
    mouse.drag((box.cx, box.cy), (box.cx + 40, box.cy))
    mouse.drag((box.cx + 20, box.cy), (box.cx + 20, box.cy + 30))
    assert [mark.annotation_type for mark in _marks(window)] == ["symbol", "ink", "ink"]
    assert (_marks(window)[0].x, _marks(window)[0].y) == (220.0, 170.0)


def test_a_click_selects_a_mark_which_can_then_be_moved_and_a_click_on_paper_sets_a_dot(correction):
    window = correction
    mouse = _pen(window, _mark("tick", "symbol", "✓"))
    box, steps = window._mark_layer.box("tick"), _steps(window)
    mouse.click((box.cx, box.cy))
    assert window._mark_selection.single == "tick" and _steps(window) == steps
    mouse.drag((box.cx, box.cy), (box.cx + 30, box.cy + 10))
    assert len(_marks(window)) == 1 and _saved_mark(window, "tick").x > 220.0
    mouse.click((60.0, 60.0))
    assert _marks(window)[-1].geometry == InkPath(((0.0, 0.0),))
    mouse.click((60.0, 60.0))
    assert window._mark_selection.single == _marks(window)[-1].annotation_id and len(_marks(window)) == 2
    assert window._mark_frame.places == {}  # a dot has no corners to pull


def test_a_stroke_stays_inside_its_region(correction):
    window = correction
    mouse = _pen(window)
    segment = window._correction_segments[0]
    mouse.drag((30.0, 60.0), (-500.0, 60.0), (-500.0, 5000.0))
    (mark,) = _marks(window)
    x0, _y0, _x1, y1 = segment.clip_box
    width, height = mark.geometry.size_pt
    assert (mark.x - width / 2, mark.y + height / 2) == pytest.approx((x0, y1), abs=0.05)


def test_losing_the_mouse_keeps_a_begun_stroke_but_sets_no_dot(correction):
    window = correction
    mouse = _pen(window)
    mouse.press((120.0, 100.0))
    window._on_correction_canvas_release(None)
    assert _marks(window) == []
    mouse.press((120.0, 100.0))
    mouse.move((180.0, 100.0))
    window._on_correction_canvas_release(None)
    assert len(_marks(window)) == 1 and window._mark_gesture is None


def test_a_corner_scales_a_stroke_without_making_it_thicker(correction):
    window = correction
    path = InkPath(((-30.0, -20.0), (30.0, -20.0), (30.0, 20.0)))
    mouse = _pen(window, _mark("ink", "ink", geometry=path, font_size=20.0))
    window._set_correction_marker_tool("check")
    window._mark_selection.select("ink")
    window._render_correction_annotations()
    frame, box = window._mark_frame.places, window._mark_layer.box("ink")
    assert {grip.kind for grip in frame} == {GripKind.SCALE, GripKind.ROTATE, GripKind.FLIP_HORIZONTAL, GripKind.FLIP_VERTICAL}
    fixed, corner, start = box.point(-1, -1), box.point(1, 1), frame[Grip(GripKind.SCALE, 1, 1)]
    mouse.drag(start, (start[0] + (corner[0] - fixed[0]) / 2, start[1] + (corner[1] - fixed[1]) / 2))
    saved = _saved_mark(window, "ink")
    assert saved.geometry.size_pt == pytest.approx((90.0, 60.0), abs=0.5) and saved.font_size == 20.0
    assert window._mark_layer.box("ink").point(-1, -1) == pytest.approx(fixed, abs=1.0)
    window._resize_selected_correction_annotation(2.0)
    assert _saved_mark(window, "ink").font_size == 22.0 and _saved_mark(window, "ink").geometry == saved.geometry


def test_a_mirrored_stroke_is_hit_where_it_is_seen(correction):
    window = correction
    path = InkPath(((-30.0, -20.0), (30.0, -20.0), (30.0, 20.0)))
    _pen(window, _mark("ink", "ink", geometry=path, mirrored=True))
    box = window._mark_layer.box("ink")
    assert window._mark_layer.mark_at(*box.point(-1, 0.5)) == "ink" and window._mark_layer.mark_at(*box.point(1, 0.5)) is None


def test_the_pen_shows_a_pencil_and_supersymbol_refuses_it(correction, monkeypatch):
    window = correction
    _pen(window)
    assert str(window._correction_canvas.cget("cursor")) == "pencil"
    told: list[str] = []
    monkeypatch.setattr("korrektor.adapters.gui.main_window_supersymbol.messagebox.showinfo", lambda _title, text, **_k: told.append(text))
    window._start_supersymbol_filter()
    assert "Freihand" in told[0] and not window._supersymbol_filter_active
