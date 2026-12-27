"""Finding places for task marks on own paper: ruling removed, connected areas, candidates, strips (synthetic pages)."""

from __future__ import annotations

import fitz
import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from korrektor.infrastructure.imaging import tuning
from korrektor.infrastructure.imaging.components import find_components
from korrektor.infrastructure.imaging.mark_candidates import cut_strip, find_candidates, writing_mask, writing_size
from korrektor.infrastructure.imaging.page_raster import rasterize_darkest
from korrektor.infrastructure.imaging.writing_ink import _SORT_OF_NINE, MARK_SCALE, page_ink

LINES = {200: "Aufgabe 2", 320: "a) erster Text", 440: "b) weiter", 560: "3."}


def _page(*, line_level: int = 120, spacing_mm: float = 5.0, squares: bool = True, tilt: float = 0.0) -> np.ndarray:
    """A sheet at `MARK_DPI` with dark ruling and four written lines starting at x = 150."""
    width, height = round(595 * MARK_SCALE), round(842 * MARK_SCALE)
    image = Image.new("L", (width, height), 250)
    draw = ImageDraw.Draw(image)
    for position in np.arange(20, max(width, height), spacing_mm * tuning.MARK_DPI / 25.4):
        draw.line((0, position, width, position), fill=line_level, width=2)
        if squares:
            draw.line((position, 0, position, height), fill=line_level, width=2)
    font = ImageFont.load_default(42)
    for y, text in LINES.items():
        draw.text((150, y), text, fill=30, font=font, anchor="lm", stroke_width=1)
    return np.asarray(image.rotate(tilt, resample=Image.Resampling.BILINEAR, fillcolor=250))


def _find(mask: np.ndarray):
    components = find_components(mask)
    return find_candidates(mask, components, writing_size(components))


def _candidates(darkest: np.ndarray):
    ink = page_ink(darkest)
    return ink, _find(writing_mask(ink.strength))


def test_the_sorting_steps_sort_every_case():
    values = [np.array([case >> position & 1 for case in range(512)]) for position in range(9)]  # 0-1 principle
    for low, high in _SORT_OF_NINE:
        values[low], values[high] = np.minimum(values[low], values[high]), np.maximum(values[low], values[high])

    assert (np.diff(np.array(values), axis=0) >= 0).all()


def test_components_match_a_plain_flood_fill():
    mask = np.random.default_rng(3).random((60, 80)) < 0.3
    seen, boxes = np.zeros_like(mask), []
    for y, x in np.argwhere(mask):
        if seen[y, x]:
            continue
        stack, members = [(y, x)], []
        seen[y, x] = True
        while stack:
            row, column = stack.pop()
            members.append((row, column))
            for r in range(max(row - 1, 0), min(row + 2, 60)):
                for c in range(max(column - 1, 0), min(column + 2, 80)):
                    if mask[r, c] and not seen[r, c]:
                        seen[r, c] = True
                        stack.append((r, c))
        rows, columns = zip(*members)
        boxes.append((min(columns), min(rows), max(columns) + 1, max(rows) + 1, len(members)))

    found = find_components(mask)

    assert sorted(zip(found.left, found.top, found.right, found.bottom, found.area)) == sorted(boxes)


def test_an_empty_raster_has_no_components_and_no_candidates():
    mask = np.zeros((10, 10), dtype=bool)

    assert find_components(mask).area.size == 0
    assert writing_size(find_components(mask)) == 0
    assert _find(mask) == []


@pytest.mark.parametrize("page", [{}, {"squares": False, "spacing_mm": 9.0}, {"line_level": 200}])
def test_ruling_disappears_and_writing_stays(page):
    strength = page_ink(_page(**page)).strength

    written = np.zeros(strength.shape, dtype=bool)
    for y in LINES:
        written[y - 40 : y + 40, 140:520] = True
    assert (strength[~written] > tuning.MARK_MASK_LEVEL).mean() < 0.001
    assert (strength[written] > tuning.MARK_MASK_LEVEL).mean() > 0.03


@pytest.mark.parametrize("tilt", [0.0, 1.5])
def test_every_written_line_starts_with_a_candidate_at_its_place_on_the_page(tilt):
    ink, candidates = _candidates(_page(tilt=tilt))
    places = np.array([ink.page_point(c.x, c.y) for c in candidates]) * MARK_SCALE

    turn = np.deg2rad(tilt)
    middle = np.array([round(595 * MARK_SCALE), round(842 * MARK_SCALE)]) / 2
    for y in LINES:
        x0, y0 = np.array([150, y]) - middle
        expected = middle + (x0 * np.cos(turn) + y0 * np.sin(turn), -x0 * np.sin(turn) + y0 * np.cos(turn))
        assert np.abs(places - expected).max(axis=1).min() < 15


def test_characters_inside_a_word_are_no_candidates():
    _ink, candidates = _candidates(_page())

    assert not [c for c in candidates if abs(c.y - 200) < 30 and 170 < c.x < 290]


def test_lines_that_hang_together_still_start_one_by_one():
    mask = np.zeros((300, 400), dtype=bool)
    for top in (50, 110, 170):
        for left in range(100 - top // 10, 300, 40):
            mask[top : top + 30, left : left + 20] = True
    mask[50:200, 190] = True  # a stroke through all three lines
    mask[240:270, 100:120] = True  # one character on its own gives the writing size
    mask[60:62, 95:300] = mask[120:122, 89:300] = mask[180:182, 83:300] = True

    found = _find(mask)

    for top in (50, 110, 170):
        assert any(abs(c.x - (100 - top // 10)) < 5 and abs(c.y - top - 15) < 12 for c in found)


def test_strips_show_large_and_small_writing_alike():
    ink, candidates = _candidates(_page())
    first = min(candidates, key=lambda c: abs(c.y - 200) + abs(c.x - 150))
    strip = cut_strip(ink.strength, first)
    half = np.asarray(Image.fromarray(ink.strength).resize((ink.strength.shape[1] // 2, ink.strength.shape[0] // 2), Image.Resampling.BOX))
    small = cut_strip(half, type(first)(first.x / 2, first.y / 2, first.height / 2, first.size / 2))

    assert strip.shape == (tuning.STRIP_HEIGHT, tuning.STRIP_WIDTH)
    assert np.corrcoef(strip.ravel(), small.ravel())[0, 1] > 0.9
    assert not strip[:, :8].any()  # free paper in front


def test_strips_may_reach_over_the_edge_of_the_page():
    ink, candidates = _candidates(_page())
    corner = type(candidates[0])(ink.strength.shape[1] - 5.0, 2.0, 30.0, 30.0)

    assert cut_strip(ink.strength, corner).shape == (tuning.STRIP_HEIGHT, tuning.STRIP_WIDTH)


def test_darkest_channel_keeps_light_pens_and_drops_korrektor_marks():
    document = fitz.open()
    page = document.new_page(width=100, height=100)
    page.draw_rect(fitz.Rect(10, 10, 30, 30), color=(0.2, 0.6, 1), fill=(0.2, 0.6, 1))
    page.add_rect_annot(fitz.Rect(60, 60, 90, 90)).update(fill_color=(1, 0, 0))

    raster = rasterize_darkest(document.load_page(0), 1.0)

    assert raster.shape == (100, 100)
    assert raster[20, 20] < 60
    assert raster[75, 75] == 255
    document.close()
