"""Size and orientation of a correction mark: limits, rotation steps, mirroring (pure).

A mark stores only ``rotation_deg`` (θ, counter-clockwise, [0, 360)) and ``mirrored``
(m). Its drawing is defined as **mirror horizontally first (if m), then rotate by θ**,
i.e. the transform ``R(θ) · H^m`` (H = horizontal mirror, flipping x). The two mirror
buttons work in screen terms on whatever is currently shown and are translated back
into this normal form:

* horizontal mirror H:   H · R(θ) · H^m = R(−θ) · H^(m+1)        -> (−θ, not m)
* vertical mirror V:     V = R(180°) · H, so V · R(θ) · H^m = R(180° − θ) · H^(m+1)
                                                                -> (180° − θ, not m)

(H · R(θ) = R(−θ) · H holds because mirroring reverses the rotation direction;
H² = identity, so mirroring twice restores the original.)

Example from the wish list: a mark rotated 45° to the left (θ = 45°, m = False),
mirrored vertically -> m = True, θ = 135°: "mirror horizontally, then rotate 135°
to the left" shows exactly the vertically mirrored mark.

**Any angle is valid** (`wrap_rotation_deg`). The 15° steps are a rule of the controls,
not of the data: the buttons always land on a step (`rotated`), the turning point does
unless Shift is held (`snap_rotation_deg`).
"""

from __future__ import annotations

from dataclasses import dataclass

MARK_ROTATION_STEP_DEG = 15.0
"""Step of the rotate buttons and of the turning point (user decision 2026-11-29)."""

MIN_MARK_SIZE_PT = 8.0
MAX_MARK_SIZE_PT = 96.0
DEFAULT_MARK_SIZE_PT = 14.0


def clamp_mark_size(raw: object) -> float:
    """``raw`` as a mark's ``font_size`` within the limits; `DEFAULT_MARK_SIZE_PT` if it is no number."""
    try:
        size = float(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        size = DEFAULT_MARK_SIZE_PT
    return max(MIN_MARK_SIZE_PT, min(MAX_MARK_SIZE_PT, size))


def wrap_rotation_deg(raw_deg: float) -> float:
    """Any angle as one in [0, 360), to a hundredth of a degree."""
    return round(float(raw_deg) % 360.0, 2) % 360.0


def snap_rotation_deg(raw_deg: float) -> float:
    """The nearest `MARK_ROTATION_STEP_DEG` step in [0, 360) (exact halves: Python's round-half-to-even)."""
    return wrap_rotation_deg(round(float(raw_deg) / MARK_ROTATION_STEP_DEG) * MARK_ROTATION_STEP_DEG)


@dataclass(frozen=True)
class Orientation:
    """Stored orientation of a mark: ``rotation_deg`` and ``mirrored``."""

    rotation_deg: float
    mirrored: bool

    @classmethod
    def of(cls, rotation_deg: float, mirrored: bool) -> "Orientation":
        """Orientation with the angle wrapped into [0, 360)."""
        return cls(wrap_rotation_deg(rotation_deg), bool(mirrored))


def rotated(orientation: Orientation, delta_deg: float) -> Orientation:
    """Turn the shown mark by ``delta_deg`` (positive = counter-clockwise) onto the nearest step; the mirror flag stays.

    From a free angle the first press therefore turns a little more or less than a full step.
    """
    return Orientation.of(snap_rotation_deg(orientation.rotation_deg + delta_deg), orientation.mirrored)


def flipped_horizontally(orientation: Orientation) -> Orientation:
    """Mirror the shown mark left/right: ``(θ, m) -> (−θ, not m)``."""
    return Orientation.of(-orientation.rotation_deg, not orientation.mirrored)


def flipped_vertically(orientation: Orientation) -> Orientation:
    """Mirror the shown mark top/bottom: ``(θ, m) -> (180° − θ, not m)``."""
    return Orientation.of(180.0 - orientation.rotation_deg, not orientation.mirrored)
