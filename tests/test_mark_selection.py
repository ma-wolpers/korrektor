"""Selecting several marks and the ways they go together (no window)."""

from __future__ import annotations

import pytest

from korrektor.adapters.gui.mark_selection import MarkSelection
from korrektor.core.domain.annotation_move import DUPLICATE_SHIFT_PT, duplicate_shift, shared_way

BOX = (0.0, 0.0, 100.0, 100.0)


def test_marks_come_and_go_in_the_order_they_were_selected():
    selection = MarkSelection()
    selection.select("a")
    assert selection.single == "a"
    selection.toggle("b")
    selection.add(["c", "a"])
    assert selection.ids == ("a", "b", "c") and selection.single is None
    selection.toggle("b")
    selection.retain({"c"})
    assert selection.ids == ("c",) and selection.single == "c"
    selection.select("x", "y", "x")
    assert selection.ids == ("x", "y")
    selection.clear()
    assert selection.ids == () and selection.single is None


@pytest.mark.parametrize(
    ("way", "expected"),
    [((10, 10), (10, 10)), ((50, 0), (20, 0)), ((-50, 5), (-10, 5)), ((0, 900), (0, 40)), ((0, 0), (0, 0))],
)
def test_the_way_ends_where_the_first_mark_reaches_its_edge(way, expected):
    marks = [((10.0, 50.0), BOX, 1.0), ((80.0, 60.0), BOX, 1.0)]
    assert shared_way(marks, way) == expected


def test_the_way_is_measured_in_pixels_of_each_page_and_a_mark_outside_can_come_back():
    assert shared_way([((90.0, 50.0), BOX, 3.0)], (100, 0)) == (30.0, 0)
    assert shared_way([((120.0, 50.0), BOX, 1.0)], (10, 0)) == (0.0, 0)
    assert shared_way([((120.0, 50.0), BOX, 1.0)], (-10, 0)) == (-10, 0)


def test_copies_lie_beside_the_originals_also_in_the_corner():
    step = DUPLICATE_SHIFT_PT
    assert duplicate_shift([((50.0, 50.0), BOX)]) == (step, step)
    assert duplicate_shift([((100.0, 50.0), BOX), ((40.0, 100.0), BOX)]) == (-step, -step)
    assert duplicate_shift([((98.0, 50.0), BOX)]) == (-step, step)
