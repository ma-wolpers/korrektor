"""Pure page geometry of the Scan-Werkstatt: rotation and scale around the page center (no PDF library).

Coordinates are PDF points of the *visible* page, origin top-left, y down -
the convention of `PdfAnnotation.x/y` and the extra-page boxes. Rotation
angles are degrees, **positive = clockwise** (Strg+→). One source of truth
for both the page content (`infrastructure/pdf/page_editing.py`) and the
re-mapping of marks, so preview, written PDF and moved marks always agree.
"""

from __future__ import annotations

import math
from dataclasses import dataclass


def normalize_rotation(degrees: float) -> float:
    """Map any angle to (-180, 180]."""
    value = math.fmod(float(degrees), 360.0)
    if value <= -180.0:
        value += 360.0
    elif value > 180.0:
        value -= 360.0
    return 0.0 if abs(value) < 1e-9 else value


def quarter_turns(degrees: float) -> int:
    """Number of clockwise quarter turns contained in ``degrees`` (nearest multiple of 90°)."""
    return int(round(normalize_rotation(degrees) / 90.0)) % 4


@dataclass(frozen=True)
class PageTransform:
    """How one source page maps onto its edited page.

    The edited page keeps the source size (width/height swapped after an odd
    number of quarter turns); the content is rotated clockwise by
    ``rotation_deg`` and scaled by ``scale`` around the page center and then
    shifted by ``offset_x``/``offset_y`` points (in coordinates of the edited
    page, positive = right/down). Content pushed over the edge is clipped,
    uncovered areas stay white.

    ``scale`` is 1.0 except where a scan is laid onto the printed exam it was
    printed from (Auto-Justierung "Mit Blattwerk-Klausur"): printers shrink a
    page ("an Seite anpassen") by a few per cent, so the scan's content is
    enlarged back by the inverse factor. Marks keep their size, only their
    anchors move (`map_point`).
    """

    source_width: float
    source_height: float
    rotation_deg: float
    offset_x: float = 0.0
    offset_y: float = 0.0
    scale: float = 1.0

    @property
    def target_size(self) -> tuple[float, float]:
        """Width and height of the edited page."""
        if quarter_turns(self.rotation_deg) % 2:
            return self.source_height, self.source_width
        return self.source_width, self.source_height

    def affine(self) -> tuple[float, float, float, float, float, float]:
        """Coefficients ``(a, b, c, d, e, f)`` of the source -> edited page map: ``x' = a·x + b·y + c``, ``y' = d·x + e·y + f``.

        The one formula of the edit geometry: `map_point` (marks, boxes) and
        the raster transformation of the Scan-Werkstatt analysis and
        Superseite overlay (`infrastructure/imaging/page_raster.py`) all use
        it, so they can never disagree. Rotation clockwise positive and the
        scale around the source center, the center lands on the target center,
        then the shift (points, right/down positive) is added.
        """
        rad = math.radians(self.rotation_deg)
        cos, sin = math.cos(rad) * self.scale, math.sin(rad) * self.scale
        center_x, center_y = self.source_width / 2, self.source_height / 2
        target_width, target_height = self.target_size
        return (
            cos,
            -sin,
            target_width / 2 - center_x * cos + center_y * sin + self.offset_x,
            sin,
            cos,
            target_height / 2 - center_x * sin - center_y * cos + self.offset_y,
        )

    def map_point(self, x: float, y: float) -> tuple[float, float]:
        """Map a point of the source page to the edited page (center rotation clockwise positive, then the shift)."""
        a, b, c, d, e, f = self.affine()
        return a * x + b * y + c, d * x + e * y + f

    def bounding_box_of_rotated_source(self) -> tuple[float, float, float, float]:
        """Rectangle (on the edited page) the rotated and scaled source page occupies - centered, then shifted; used for drawing."""
        rad = math.radians(self.rotation_deg)
        width = (self.source_width * abs(math.cos(rad)) + self.source_height * abs(math.sin(rad))) * self.scale
        height = (self.source_width * abs(math.sin(rad)) + self.source_height * abs(math.cos(rad))) * self.scale
        target_width, target_height = self.target_size
        return (
            target_width / 2 - width / 2 + self.offset_x,
            target_height / 2 - height / 2 + self.offset_y,
            target_width / 2 + width / 2 + self.offset_x,
            target_height / 2 + height / 2 + self.offset_y,
        )
