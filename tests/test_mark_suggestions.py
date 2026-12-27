"""From read pages to frames (`core/domain/mark_suggestions`): invented pages, no images."""

from __future__ import annotations

from korrektor.core.domain.mark_sequence import MarkEvidence
from korrektor.core.domain.mark_suggestions import ReadPage, SettledFrame, marks_of, renewed, suggest_zuschnitt

TASKS = ["1A", "1B", "1C", "2A", "2B", "2C", "2D"]
SIZE = 10.0


def _page(number: int, lines: dict[int, tuple[int, str] | None]) -> ReadPage:
    """A page with one written line per entry; a written form makes the line start look clearly like that mark."""
    writing = [(x, y - 5.0, x + 8.0, y + 5.0) for y in lines for x in range(50, 300, 10)]
    evidence = [MarkEvidence(number, 50.0, float(y), SIZE, {form: 6.0}) for y, form in lines.items() if form]
    return ReadPage(number, 600.0, 800.0, writing, SIZE, evidence)


def _frame(page: int, line: float, *codes: str) -> SettledFrame:
    """A settled frame around the written line at height ``line``."""
    return SettledFrame(page, (40.0, line - 15.0, 500.0, line + 15.0), codes)


def _texts(pages: list[ReadPage], *settled: SettledFrame) -> list[tuple[int, str]]:
    return [(region.page, region.text) for region in suggest_zuschnitt(pages, TASKS, settled)]


def test_marks_and_frames_run_on_over_the_pages():
    pages = [_page(0, {100: (2, "A"), 130: None}), _page(1, {60: None, 90: None, 200: (0, "B"), 230: None})]

    assert [(place.page, mark.code) for place, mark in marks_of(pages, TASKS)] == [(0, "2A"), (1, "2B")]
    assert _texts(pages) == [(0, "2A"), (1, "2A"), (1, "2B")]


def test_completing_one_letter_completes_the_ones_below():
    pages = [_page(0, {100: (0, "B"), 200: (0, "C")}), _page(1, {100: (0, "D")})]

    assert _texts(pages) == [(0, "B"), (0, "C"), (1, "2D")]
    assert _texts(pages, _frame(0, 100, "2B")) == [(0, "2C"), (1, "2D")]


def test_a_settled_frame_counts_without_a_readable_mark_and_on_a_page_never_read():
    pages = [_page(3, {100: (0, "C"), 200: (0, "D")})]

    assert _texts(pages) == [(3, "C"), (3, "2D")]
    assert _texts(pages, _frame(1, 300, "2A", "2B")) == [(3, "2C"), (3, "2D")]
    assert _texts([_page(3, {60: None, 90: None})], _frame(1, 300, "2B")) == [(3, "2B")]


def test_what_was_read_inside_a_settled_frame_no_longer_misleads():
    misread = [_page(0, {100: (1, "A"), 200: (0, "B"), 300: (0, "C")})]

    assert _texts(misread) == [(0, "1A"), (0, "1B"), (0, "1C")]
    assert _texts(misread, _frame(0, 100, "2A")) == [(0, "2B"), (0, "2C")]


def test_a_settled_task_outside_the_list_changes_nothing():
    pages = [_page(0, {100: (2, "A"), 200: (0, "B")})]

    assert _texts(pages, _frame(1, 100, "7X", "2.1A")) == [(0, "2A"), (0, "2B")]


def test_a_frame_keeps_its_place_and_takes_the_new_text():
    pages = [_page(0, {100: (0, "B"), 200: (0, "C")})]
    old = suggest_zuschnitt(pages, TASKS)
    now = suggest_zuschnitt(pages, TASKS, [_frame(0, 100, "2B")])

    assert [region.text for region in old] == ["B", "C"]
    assert renewed(old[1], now).text == "2C" and renewed(old[1], now).box == old[1].box
    assert renewed(old[0], now) == old[0]


def test_a_person_without_writing_gets_no_frame():
    assert _texts([ReadPage(0, 600.0, 800.0, [], 0.0, [])]) == []
