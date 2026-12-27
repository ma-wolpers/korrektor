"""Frames from task marks (`core/domain/mark_regions`): invented pages, no images."""

from __future__ import annotations

import pytest

from korrektor.core.domain.mark_regions import COMMENT_MARGIN, GOLDEN_SECTION, PlacedMark, WrittenPage, suggest_regions

TASKS = ["1A", "1B", "1C", "2A", "2B", "3", "4A", "4B"]
WIDTH, HEIGHT, SIZE = 600.0, 800.0, 10.0


def _page(number: int, lines: dict[int, str | None], right: float = 300.0) -> WrittenPage:
    """A page with one written line per entry (key = middle of the line); a text is a mark at the start of its line."""
    writing = [(x, y - 5.0, x + 8.0, y + 5.0) for y in lines for x in range(50, int(right), 10)]
    return WrittenPage(number, WIDTH, HEIGHT, writing, SIZE, [PlacedMark(y, code) for y, code in lines.items() if code])


def _texts(*pages: WrittenPage) -> list[tuple[int, str]]:
    return [(region.page, region.text) for region in suggest_regions(pages, TASKS)]


def test_a_task_reaches_down_to_the_next_mark():
    first, second = suggest_regions([_page(1, {100: "2A", 130: None, 160: None, 200: "2B", 230: None})], TASKS)

    assert (first.text, second.text) == ("2A", "2B")
    assert first.box[1::2] == pytest.approx((95 - 15, 165 + 15))
    assert second.box[1::2] == pytest.approx((195 - 15, 235 + 15))


def test_frames_keep_their_room_even_if_they_overlap():
    first, second = suggest_regions([_page(1, {10: "2A", 30: "2B"})], TASKS)

    assert first.box[1] == 0.0  # the sheet ends there
    assert first.box[3] == pytest.approx(35 - 20 + 15) and second.box[1] == pytest.approx(25 - 15)


def test_a_heading_belongs_to_the_subtask_below():
    regions = suggest_regions([_page(1, {100: "2", 130: "2A", 160: None, 200: "2B"})], TASKS)

    assert [region.text for region in regions] == ["2A", "2B"]
    assert regions[0].box[1] < 95


def test_a_heading_without_subtasks_stands_for_all_of_them():
    assert _texts(_page(1, {100: "1", 130: None, 200: "2A", 300: "3"})) == [(1, "1A-C"), (1, "2A"), (1, "3")]


def test_a_heading_with_text_stands_for_the_subtasks_before_the_first_marked_one():
    assert _texts(_page(1, {100: "1", 130: None, 160: None, 200: "C"})) == [(1, "1A-B"), (1, "C")]


def test_a_heading_right_above_a_later_subtask_belongs_to_it():
    assert _texts(_page(1, {100: "4", 130: "B", 160: None})) == [(1, "B")]


def test_writing_above_the_first_mark_continues_the_page_before():
    assert _texts(_page(1, {100: "2A"}), _page(2, {60: None, 90: None, 200: "2B"}), _page(3, {60: None})) == [
        (1, "2A"), (2, "2A"), (2, "2B"), (3, "2B"),
    ]  # fmt: skip


def test_writing_without_any_known_task_stays_empty():
    assert _texts(_page(1, {60: None, 90: None, 200: "2B"})) == [(1, ""), (1, "2B")]


def test_a_heading_at_the_foot_of_a_page_takes_the_task_of_the_next_page():
    assert _texts(_page(1, {700: "2"}), _page(2, {60: "2A", 90: None})) == [(1, "2A"), (2, "2A")]


@pytest.mark.parametrize(
    ("right", "edge"),
    [(300.0, GOLDEN_SECTION * WIDTH), (350.0, 348.0 + COMMENT_MARGIN * WIDTH), (450.0, 448.0 + COMMENT_MARGIN * WIDTH), (590.0, WIDTH)],
)
def test_width_ends_at_the_golden_section_or_behind_the_writing(right, edge):
    (region,) = suggest_regions([_page(1, {100: "2A"}, right)], TASKS)

    assert region.box[2] == pytest.approx(edge)
    assert region.box[0] < 50


def test_an_empty_page_gets_no_frame():
    assert suggest_regions([WrittenPage(1, WIDTH, HEIGHT, [], SIZE, [])], TASKS) == []
