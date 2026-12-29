"""Orientation algebra: mirror first, then rotate; the two mirror buttons in screen terms."""

from __future__ import annotations

import itertools

import pytest
from PIL import Image

from korrektor.core.domain.mark_transform import (
    MARK_ROTATION_STEP_DEG,
    Orientation,
    clamp_mark_size,
    flipped_horizontally,
    flipped_vertically,
    rotated,
    snap_rotation_deg,
    wrap_rotation_deg,
)
from korrektor.infrastructure.rendering.mark_renderer import MarkStyle, render_mark_image

GRID = [MARK_ROTATION_STEP_DEG * step for step in range(round(360 / MARK_ROTATION_STEP_DEG))]


def test_wish_list_example_45_left_mirrored_vertically_is_mirrored_and_135_left():
    assert flipped_vertically(Orientation.of(45.0, False)) == Orientation(135.0, True)


@pytest.mark.parametrize(("theta", "mirrored"), itertools.product([*GRID, 20.56, 37.0], [False, True]))
def test_mirroring_twice_restores_and_h_then_v_is_a_half_turn(theta, mirrored):
    start = Orientation.of(theta, mirrored)
    assert flipped_horizontally(flipped_horizontally(start)) == start
    assert flipped_vertically(flipped_vertically(start)) == start
    assert flipped_vertically(flipped_horizontally(start)) == Orientation.of(theta + 180.0, mirrored)


def test_the_buttons_turn_onto_the_15_degree_steps_and_keep_the_mirror_flag():
    assert rotated(Orientation.of(0.0, True), -45.0) == Orientation(315.0, True)
    assert rotated(Orientation.of(30.0, False), -15.0) == Orientation(15.0, False)
    # from a free angle (turned with Shift) onto the next step, always in the direction pressed
    assert rotated(Orientation.of(37.0, False), 15.0).rotation_deg == 45.0
    assert rotated(Orientation.of(37.0, False), -15.0).rotation_deg == 15.0


def test_any_angle_is_kept_and_wrapped():
    assert Orientation.of(7.0, False).rotation_deg == 7.0
    assert Orientation.of(-90.0, False).rotation_deg == 270.0
    assert [wrap_rotation_deg(raw) for raw in (0, 360, -0.001, 359.999, 455, 20.5604)] == [0.0, 0.0, 0.0, 0.0, 95.0, 20.56]


def test_snapping_goes_to_the_nearest_15_and_wraps():
    raw = (0.0, 8.0, 22.0, -15.0, 89.0, 50.0, -45.0, -90.0, 360.0, 455.0, 355.0)
    assert [snap_rotation_deg(value) for value in raw] == [0.0, 15.0, 15.0, 345.0, 90.0, 45.0, 315.0, 270.0, 0.0, 90.0, 0.0]


def test_the_size_stays_within_its_limits():
    assert [clamp_mark_size(raw) for raw in (3, 20, 500, "12,5", None)] == [8.0, 20.0, 96.0, 14.0, 14.0]


def _pixels(orientation: Orientation) -> Image.Image:
    return render_mark_image(
        MarkStyle("symbol", "sym:arrow_curved", "#d62828", 20.0, orientation.rotation_deg, orientation.mirrored), 2.0
    )


@pytest.mark.parametrize("theta", [0.0, 90.0, 180.0, 270.0])
@pytest.mark.parametrize("mirrored", [False, True])
def test_mirror_buttons_mirror_what_is_shown(theta, mirrored):
    """The stored normal form after a button press draws exactly the mirrored picture."""
    start = Orientation.of(theta, mirrored)
    shown = _pixels(start)
    horizontal = _pixels(flipped_horizontally(start))
    vertical = _pixels(flipped_vertically(start))
    assert horizontal.tobytes() == shown.transpose(Image.Transpose.FLIP_LEFT_RIGHT).tobytes()
    assert vertical.tobytes() == shown.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
