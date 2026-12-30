"""Several marks on the correction canvas (real handlers): selecting, moving, changing, duplicating, copying."""

from __future__ import annotations

import pytest
from correction_mouse import ALT, CTRL, SHIFT, Mouse
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)

from korrektor.adapters.gui.main_window_correction_look import MainWindowCorrectionLookMixin
from korrektor.core.domain.mark_geometry import BoxExtent
from korrektor.core.domain.mark_transform import flipped_horizontally, rotated
from korrektor.core.domain.models import PdfAnnotation


def _mark(name: str, x: float, y: float, content: str = "✓", kind: str = "symbol", **fields) -> PdfAnnotation:
    values = {"task_code": "1A", "region_id": "sup", "font_size": 20.0} | fields
    return PdfAnnotation(name, "Anna.pdf", 1, kind, content, "#d62828", x, y, **values)


@pytest.fixture
def three(correction):  # noqa: F811
    """Marks a, b and c side by side; nothing selected."""
    _add_marks(correction, _mark("a", 100, 100), _mark("b", 200, 100), _mark("c", 300, 200))
    correction._mark_selection.clear()
    correction._render_correction_annotations()
    correction.deps.undo_history.discard(lambda _step: True)  # the window is shared by all tests of this file
    return correction


def _at(window, name: str) -> tuple[float, float]:
    box = window._mark_layer.box(name)
    return box.cx, box.cy


def _lie_at(window, **places: tuple[float, float]) -> bool:
    """Whether these marks lie there (half a point off at most: the pointer moves in whole pixels)."""
    marks = {mark.annotation_id: mark for mark in window._current_exam.pdf_annotations}
    return all((marks[name].x, marks[name].y) == pytest.approx(place, abs=0.5) for name, place in places.items())


def _steps(window) -> int:
    return len(window.deps.undo_history._undo_stack)


def _select(window, *names: str) -> None:
    window._mark_selection.select(*names)
    window._render_correction_annotations()


def _usable(window) -> list[bool]:
    """Which commands of the drawer "Auswählen" can be used now."""
    return [window._tool_bar_model.is_enabled(command.item.key) for command in window._selection_commands_on_bar]


def test_ticks_set_one_below_the_other_never_hit_the_arrows_of_the_last_one(correction):  # noqa: F811
    """Line by line downwards at the usual line heights: every click sets a tick and leaves the last one as it was.

    Places in page points, so the claim holds at every width of the scan (a
    wider scan draws page and ticks larger alike). Lines 10.5-14 pt apart
    (3.7-5 mm, squared paper is 5 mm): a tick of 14 pt is about 16 pt high, so
    a click less than half of that below it lands on the tick and selects it,
    as a click on a mark should. (Until the scan got the free width this test
    clicked 8.5 pt below the first tick and passed by one pixel.)
    """
    correction._set_correction_marker_tool("check")
    before, mouse = len(correction._current_exam.pdf_annotations), Mouse(correction)
    segment = correction._correction_segments[0]
    points = ((93.2, 54.2), (97.5, 64.7), (93.2, 76.2), (88.9, 88.7), (93.9, 101.7), (89.7, 115.7))
    for line, (x, y) in enumerate(points, start=1):
        mouse.click(tuple(round(value) for value in correction._pdf_to_canvas_coords(x, y, segment)))
        marks = correction._current_exam.pdf_annotations[before:]
        assert len(marks) == line and not any(mark.mirrored or mark.rotation_deg for mark in marks)


def test_shift_click_takes_marks_in_and_out(three):
    mouse = Mouse(three)
    mouse.click(_at(three, "a"))
    mouse.click(_at(three, "b"), keys=SHIFT)
    assert three._mark_selection.ids == ("a", "b") and three._mark_frame.visible and three._mark_frame.places == {}
    assert three._correction_sync_info_var.get() == "2 Markierungen ausgewählt"
    assert _usable(three) == [True] * 6 + [False] * 2  # Durchdrücken and Entkoppeln work on one mark
    mouse.click(_at(three, "a"), keys=SHIFT)
    assert three._mark_selection.single == "b" and len(three._mark_frame.places) == 7
    assert _steps(three) == 0 and len(three._current_exam.pdf_annotations) == 3


def test_the_selection_rectangle_takes_what_lies_in_it_as_a_whole(three):
    _add_marks(three, _mark("frame", 150, 100, "sym:frame", geometry=BoxExtent(250.0, 90.0)))
    _select(three, "c")
    (ax, ay), (bx, by) = _at(three, "a"), _at(three, "b")
    mouse = Mouse(three)
    mouse.press((bx + 40, by + 40), SHIFT)
    mouse.move((ax - 40, ay - 40), SHIFT)
    assert three._mark_selection.ids == ("c", "a", "b")
    mouse.move((bx - 40, ay - 40), SHIFT)
    assert three._mark_selection.ids == ("c", "b")  # it follows the pointer in both directions
    mouse.release((bx - 40, ay - 40))
    assert three._mark_selection.ids == ("c", "b") and three._mark_gesture is None
    assert len(three._current_exam.pdf_annotations) == 4 and _steps(three) == 0


def test_with_the_select_tool_a_rectangle_needs_no_shift_and_replaces_the_selection(three):
    three._set_correction_marker_tool("select")
    _select(three, "c")
    (ax, ay), (bx, by) = _at(three, "a"), _at(three, "b")
    mouse = Mouse(three)
    mouse.press((bx + 40, by + 40))
    assert three._mark_selection.ids == ()
    mouse.move((ax - 40, ay - 40))
    assert three._mark_selection.ids == ("a", "b") and three._mark_frame.visible
    mouse.release((ax - 40, ay - 40))
    assert three._mark_selection.ids == ("a", "b") and three._mark_gesture is None

    mouse.click((bx + 40, by + 40))  # a click on a free spot only takes the selection away
    assert three._mark_selection.ids == () and len(three._current_exam.pdf_annotations) == 3 and _steps(three) == 0
    mouse.press((bx + 40, by + 40), SHIFT)  # with Shift as with any other tool: added
    mouse.release((bx + 40, by + 40))
    mouse.click(_at(three, "c"))
    assert three._mark_selection.single == "c"
    three._set_correction_marker_tool("check")


def test_dragging_one_of_them_moves_all_and_the_distances_stay_at_the_edge(three):
    _select(three, "a", "c")
    scale, start = three._correction_segments[0].scale, _at(three, "a")
    mouse = Mouse(three)
    mouse.press(start)
    mouse.move((start[0] + 5000, start[1] + 10 * scale))
    assert _lie_at(three, a=(200, 110), b=(200, 100), c=(400, 210))  # c reached the edge of its region
    mouse.move((start[0] + 20 * scale, start[1]))
    mouse.release((start[0] + 20 * scale, start[1]))
    assert _lie_at(three, a=(120, 100), b=(200, 100), c=(320, 200))
    assert _steps(three) == 1 and three._mark_selection.ids == ("a", "c") and _saved_mark(three, "c").x == pytest.approx(320, abs=0.5)
    three._controller.undo()
    assert [_saved_mark(three, name).x for name in "abc"] == [100, 200, 300]


def test_a_click_on_one_of_them_selects_only_this_one(three):
    _select(three, "a", "b", "c")
    x, y = _at(three, "b")
    Mouse(three).drag((x, y), (x + 2, y + 1))
    assert three._mark_selection.single == "b" and _steps(three) == 0 and _lie_at(three, b=(200, 100))


def test_each_stays_in_its_own_region(three):
    _add_marks(three, PdfAnnotation(
        "d", "Anna.pdf", 2, "symbol", "✓", "#d62828", 100, 500, task_code="1A", region_id="anna2", font_size=20.0))
    _select(three, "a", "d")
    x, y = _at(three, "a")
    Mouse(three).drag((x, y), (x, y + 3000))
    marks = {mark.annotation_id: mark for mark in three._current_exam.pdf_annotations}
    assert (marks["a"].region_id, marks["d"].region_id) == ("sup", "anna2")
    assert marks["d"].y == pytest.approx(600) and marks["a"].y == pytest.approx(200, abs=1)


def test_the_groups_move_along_and_alt_leaves_them(three):
    base = _mark("s", 100, 200, sync_group_id="sg")
    other = PdfAnnotation("s2", "Ben.pdf", 1, "symbol", "✓", "#d62828", 100, 200, task_code="1A", region_id="sup", sync_group_id="sg")
    _add_marks(three, base, other)
    _select(three, "a", "s")
    scale = three._correction_segments[0].scale
    x, y = _at(three, "a")
    Mouse(three).drag((x, y), (x + 30 * scale, y))
    assert _saved_mark(three, "s2").x == pytest.approx(130, abs=0.5)
    x, y = _at(three, "a")
    Mouse(three).drag((x, y), (x + 30 * scale, y), keys=ALT)
    assert _saved_mark(three, "s").x == pytest.approx(160, abs=0.5) and _saved_mark(three, "s").position_detached
    assert _saved_mark(three, "s2").x == pytest.approx(130, abs=0.5)


def test_commands_change_all_of_them_in_one_step(three):
    _add_marks(three, _mark("t", 150, 250, "Text", "text"), _mark("h", 200, 250, "sym:highlight"))
    _select(three, "a", "t", "h")
    size = three._annotation_by_id("h").geometry
    three._resize_selected_correction_annotation(2.0)
    assert [_saved_mark(three, name).font_size for name in "abth"] == [22, 20, 22, 20]
    assert "Textmarker nicht" in three._status_var.get() and _saved_mark(three, "h").geometry == size
    three._reorient_selected_correction_annotation(lambda old: rotated(old, 15.0), mirrors=False)
    assert [_saved_mark(three, name).rotation_deg for name in "abth"] == [15, 0, 15, 15]
    three._reorient_selected_correction_annotation(flipped_horizontally, mirrors=True)
    assert [_saved_mark(three, name).mirrored for name in "abth"] == [True, False, False, True]
    assert "Texte nicht" in three._status_var.get()
    MainWindowCorrectionLookMixin._choose_mark_color(three, "#1d4ed8")
    assert [_saved_mark(three, name).color_hex for name in "abth"] == ["#1d4ed8", "#d62828", "#1d4ed8", "#1d4ed8"]
    assert _steps(three) == 4
    assert three._delete_selected_correction_annotation() and [mark.annotation_id for mark in three._current_exam.pdf_annotations] == ["b", "c"]


def test_ctrl_d_sets_copies_beside_the_originals_and_selects_them(three):
    _add_marks(three, _mark("s", 100, 200, sync_group_id="sg"))
    _select(three, "b", "s")
    assert three._on_ctrl_d_key(None) is not None
    copies = three._current_exam.pdf_annotations[-2:]
    assert [(mark.x, mark.y, mark.sync_group_id) for mark in copies] == [(212, 112, ""), (112, 212, "")]
    assert three._mark_selection.ids == tuple(mark.annotation_id for mark in copies) and _steps(three) == 1


def test_ctrl_drag_leaves_the_original_and_a_ctrl_click_makes_nothing(three):
    scale, mouse = three._correction_segments[0].scale, Mouse(three)
    x, y = _at(three, "a")
    mouse.click((x, y), keys=CTRL)
    assert len(three._current_exam.pdf_annotations) == 3 and _steps(three) == 0
    mouse.drag((x, y), (x + 40 * scale, y + 30 * scale), keys=CTRL)
    copy = three._current_exam.pdf_annotations[-1]
    assert _lie_at(three, a=(100, 100)) and (copy.x, copy.y) == pytest.approx((140, 130), abs=0.5)
    assert three._mark_selection.single == copy.annotation_id and _steps(three) == 1
    _select(three, "b", "c")
    x, y = _at(three, "b")
    mouse.drag((x, y), (x, y + 30 * scale), keys=CTRL)
    assert len(three._current_exam.pdf_annotations) == 6 and len(three._mark_selection.ids) == 2 and _steps(three) == 2
    assert _lie_at(three, b=(200, 100))


def test_several_marks_are_copied_and_pasted_together(three):
    three._current_exam.pdf_annotations.append(
        PdfAnnotation("d", "Anna.pdf", 2, "symbol", "✗", "#d62828", 100, 500, task_code="1A", region_id="anna2", font_size=20.0)
    )
    _select(three, "a", "b", "d")
    assert three._copy_selected_correction_annotation() and three._status_var.get() == "3 Markierungen kopiert"
    assert three._paste_correction_annotation()
    pasted = three._current_exam.pdf_annotations[-3:]
    assert [(mark.region_id, mark.page_number) for mark in pasted] == [("sup", 1), ("sup", 1), ("anna2", 2)]
    assert pasted[2].y == pytest.approx(500) and _steps(three) == 1
