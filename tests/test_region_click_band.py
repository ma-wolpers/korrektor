"""The 1 cm click band inside a Zuschnitt frame (`band_rects`): four strips, capped for small frames."""

from __future__ import annotations

import pytest

from korrektor.adapters.gui.region_click_band import CLICK_BAND_PT, band_rects


def test_four_strips_without_overlapping_corners():
    assert band_rects((0, 0, 100, 80), 10, 5) == [
        (0, 0, 100, 5),
        (0, 75, 100, 80),
        (0, 5, 10, 75),
        (90, 5, 100, 75),
    ]


def test_a_frame_smaller_than_two_bands_is_filled_completely():
    strips = band_rects((0, 0, 12, 8), 10, 10)
    assert strips == [(0, 0, 12, 4), (0, 4, 12, 8)]
    assert sum((x1 - x0) * (y1 - y0) for x0, y0, x1, y1 in strips) == 12 * 8


def test_narrow_frame_keeps_full_side_strips():
    assert band_rects((0, 0, 8, 100), 10, 10) == [
        (0, 0, 8, 10),
        (0, 90, 8, 100),
        (0, 10, 4, 90),
        (4, 10, 8, 90),
    ]


def test_one_centimetre_in_points():
    assert CLICK_BAND_PT == pytest.approx(28.3465, abs=1e-3)
