"""Canvas geometry of image marks: bbox centre = anchor, selection frame, hit test, drag, rotation."""

from __future__ import annotations

from dataclasses import replace

import pytest
from test_correction_segments_tk import _add_marks, _drag_mark, _Pointer, _saved_mark, correction  # noqa: F401  (fixture)

from korrektor.core.domain.mark_geometry import LineExtent
from korrektor.core.domain.mark_transform import flipped_horizontally, flipped_vertically, rotated
from korrektor.core.domain.models import PdfAnnotation

MARKS = [
    PdfAnnotation("g-sym", "Anna.pdf", 1, "symbol", "✓", "#d62828", 120, 120, task_code="1A", region_id="sup"),
    PdfAnnotation("g-arrow", "Anna.pdf", 1, "symbol", "sym:arrow_straight", "#d62828", 200, 150, task_code="1A", region_id="sup", rotation_deg=90.0),
    PdfAnnotation("g-mirror", "Anna.pdf", 1, "symbol", "sym:arrow_curved", "#d62828", 260, 200, task_code="1A", region_id="sup", mirrored=True),
    PdfAnnotation("g-text", "Anna.pdf", 1, "text", "Gut $x^2$", "#1d4ed8", 150, 250, task_code="1A", region_id="sup"),
]


def _centre(window, annotation_id: str) -> tuple[float, float]:
    left, top, right, bottom = window._correction_canvas.bbox(window._mark_layer.items[annotation_id])
    return (left + right) / 2.0, (top + bottom) / 2.0


def _anchor(window, annotation_id: str) -> tuple[float, float]:
    mark = window._annotation_by_id(annotation_id)
    return window._pdf_to_canvas_coords(mark.x, mark.y, window._segment_for_annotation(mark))


@pytest.fixture
def marks(correction):
    _add_marks(correction, *[PdfAnnotation(**{slot: getattr(m, slot) for slot in PdfAnnotation.__slots__}) for m in MARKS])
    return correction


@pytest.mark.parametrize("annotation_id", [m.annotation_id for m in MARKS])
def test_image_centre_is_the_anchor_point(marks, annotation_id):
    window = marks
    assert window._correction_canvas.type(window._mark_layer.items[annotation_id]) == "image"
    assert _centre(window, annotation_id) == pytest.approx(_anchor(window, annotation_id), abs=1.0)


def test_selection_frame_surrounds_the_image_and_a_click_on_the_centre_hits_it(marks):
    window = marks
    canvas = window._correction_canvas
    assert not window._mark_frame.visible
    window._mark_selection.select("g-mirror")
    window._render_correction_annotations()
    left, top, right, bottom = canvas.bbox(window._mark_layer.items["g-mirror"])
    frame = canvas.bbox("bw_transform_frame")
    assert window._mark_frame.visible
    assert frame[0] < left and frame[1] < top and frame[2] > right and frame[3] > bottom
    assert window._mark_layer.mark_at(*_centre(window, "g-mirror")) == "g-mirror"


def test_a_slanted_line_is_hit_on_its_stroke_and_not_beside_it(correction):
    """Tk itself answers with the upright rectangle around the turned image, which covers everything beside the line."""
    window = correction
    line = PdfAnnotation(
        "g-line", "Anna.pdf", 1, "symbol", "sym:strike", "#d62828", 200, 170, task_code="1A", region_id="sup",
        rotation_deg=45.0, geometry=LineExtent(100.0),
    )
    _add_marks(window, line)
    x, y = _anchor(window, "g-line")
    reach = 30.0 * window._segment_for_annotation(line).scale
    assert window._mark_layer.mark_at(x + reach, y - reach) == "g-line"  # on the stroke, up to the right
    assert window._mark_layer.mark_at(x + reach, y + reach) is None
    assert window._correction_canvas.find_overlapping(x + reach, y + reach, x + reach, y + reach)[-1] == window._mark_layer.items["g-line"]


def test_of_two_marks_the_later_one_is_hit_unless_the_other_is_selected(correction):
    window = correction
    _add_marks(window, *(replace(MARKS[0], annotation_id=name) for name in ("under", "over")))
    place = _anchor(window, "under")
    assert window._mark_layer.mark_at(*place) == "over"
    window._mark_selection.select("under")
    window._render_correction_annotations()
    assert window._mark_layer.mark_at(*place) == "under"


def test_nothing_of_another_task_can_still_be_hit(marks):
    window = marks
    place = _centre(window, "g-sym")
    window._cycle_correction_main_task(1)
    assert window._mark_layer.items == {} or window._mark_layer.mark_at(*place) is None
    window._clear_correction_canvas()
    assert window._mark_layer.mark_at(*place) is None and not window._mark_frame.visible


def test_dragging_keeps_the_images_of_all_marks(marks):
    window = marks
    before = window._mark_layer.items
    start = _anchor(window, "g-text")
    window._begin_correction_annotation_drag("g-text", *start, alt_override=False)
    during = window._mark_layer.items
    canvas = window._correction_canvas
    for step in range(1, 4):
        window._on_correction_canvas_drag(_Pointer(start[0] + 10 * step - canvas.canvasx(0), start[1] - canvas.canvasy(0)))
        assert window._mark_layer.items == during  # moved, not made anew
    window._on_correction_canvas_release(None)
    assert set(before) == set(window._mark_layer.items)


def test_dragging_moves_the_centre_by_the_drag_delta(marks):
    window = marks
    start = _anchor(window, "g-text")
    target = (start[0] + 30.0, start[1] + 20.0)
    _drag_mark(window, "g-text", target)
    assert _centre(window, "g-text") == pytest.approx(target, abs=1.0)
    saved = _saved_mark(window, "g-text")
    assert (saved.x, saved.y) != (150, 250)


@pytest.mark.parametrize("change", [lambda o: rotated(o, -45.0), lambda o: rotated(o, 90.0), flipped_horizontally, flipped_vertically])
@pytest.mark.parametrize("annotation_id", ["g-sym", "g-arrow", "g-mirror"])
def test_rotating_and_mirroring_keep_the_centre(marks, annotation_id, change):
    window = marks
    before = _centre(window, annotation_id)
    window._mark_selection.select(annotation_id)
    window._reorient_selected_correction_annotation(change, mirrors=False)
    assert _centre(window, annotation_id) == pytest.approx(before, abs=1.0)
    assert _centre(window, annotation_id) == pytest.approx(_anchor(window, annotation_id), abs=1.0)


def test_copy_paste_keeps_rotation_and_mirror_flag(marks):
    window = marks
    window._mark_selection.select("g-mirror")
    window._reorient_selected_correction_annotation(lambda o: rotated(o, 45.0), mirrors=False)
    assert window._copy_selected_correction_annotation()
    before = {item.annotation_id for item in window._current_exam.pdf_annotations}
    assert window._paste_correction_annotation()
    pasted = next(item for item in window._current_exam.pdf_annotations if item.annotation_id not in before)
    assert (pasted.content, pasted.rotation_deg, pasted.mirrored) == ("sym:arrow_curved", 45.0, True)


def test_mirror_buttons_refuse_comments(marks, monkeypatch):
    from korrektor.adapters.gui import dialog_services

    shown = []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda title, text, **_: shown.append(text))
    window = marks
    window._mark_selection.select("g-text")
    window._reorient_selected_correction_annotation(flipped_horizontally, mirrors=True)
    assert window._annotation_by_id("g-text").mirrored is False
    assert "Spiegelschrift" in shown[-1]


@pytest.mark.parametrize(
    ("comment", "warned"),
    [(r"Ableitung $f'(x)=\frac{1}{2}$", False), ("kostet 5$", True), (r"$\frac{1}{$ und $x$", True)],
)
def test_inserting_a_comment_explains_bad_formulas_and_inserts_it_literally(correction, monkeypatch, comment, warned):
    from korrektor.adapters.gui import dialog_services

    warnings = []
    monkeypatch.setattr(dialog_services.messagebox, "showwarning", lambda title, text, **_: warnings.append(text))
    window = correction
    window._correction_comment_var.set(comment)
    window._insert_current_comment_into_preview_center()
    mark = window._current_exam.pdf_annotations[-1]
    assert (mark.annotation_type, mark.content) == ("text", comment)
    assert bool(warnings) is warned
    if warned:
        assert "sichtbaren $" in warnings[-1]
    assert window._correction_canvas.type(window._mark_layer.items[mark.annotation_id]) == "image"
