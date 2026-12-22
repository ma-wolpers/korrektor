"""Click band inside a Zuschnitt frame: a 1 cm wide, see-through strip along the inner edge that selects the frame.

A Tk rectangle without fill is hit only on its 2-3 px outline, which made
frames hard to click. The band is four filled rectangles with a stipple
(Tk has no real transparency on the canvas), so the page stays visible
beneath and the whole band counts as a hit - Tk hit-tests a filled item by
its shape, not by the stipple's pixels. The middle of the frame stays free,
so a new frame can still be drawn inside it.

GRENZE: the stipple is a dot pattern (every fourth pixel), not a smooth 20 %
opacity; handwriting under the band looks screened.
"""

from __future__ import annotations

from typing import Any, Sequence

CLICK_BAND_PT = 72 / 2.54  # 1 cm in PDF points (the unit of region boxes)
CLICK_BAND_STIPPLE = "gray25"

Rect = tuple[float, float, float, float]


def band_rects(coords: Rect, band_x: float, band_y: float) -> list[Rect]:
    """The four strips of a band inside ``coords`` (canvas pixels), without overlapping corners.

    Args:
        coords: ``(x0, y0, x1, y1)`` of the frame on the canvas, ``x0 <= x1``
            and ``y0 <= y1``.
        band_x: Width of the left/right strips in pixels.
        band_y: Height of the top/bottom strips in pixels.

    Returns:
        Top, bottom, left, right; each strip is at most half the frame's side,
        so a frame smaller than two bands is filled completely (by top and
        bottom only, the side strips then have no height and are left out).
    """
    x0, y0, x1, y1 = coords
    bx = max(0.0, min(band_x, (x1 - x0) / 2))
    by = max(0.0, min(band_y, (y1 - y0) / 2))
    strips = [(x0, y0, x1, y0 + by), (x0, y1 - by, x1, y1)]
    if y1 - by > y0 + by:
        strips += [(x0, y0 + by, x0 + bx, y1 - by), (x1 - bx, y0 + by, x1, y1 - by)]
    return [strip for strip in strips if strip[2] > strip[0] and strip[3] > strip[1]]


def draw_click_band(canvas: Any, coords: Rect, *, color: str, tags: Sequence[str], x_factor: float, y_factor: float) -> None:
    """Draw the click band of one frame on ``canvas`` in ``color`` with the frame's ``tags``.

    Args:
        canvas: The Zuschnitt canvas.
        coords: The frame in canvas pixels.
        color: The frame's outline colour (the band takes the same one).
        tags: The frame's tags (``"region"`` plus ``region:<id>``/``draft:<id>``),
            so the existing item click selects the frame from the band too.
        x_factor, y_factor: PDF points per canvas pixel; the band is 1 cm
            on the page whatever the zoom.
    """
    band_x = CLICK_BAND_PT / max(x_factor, 1e-9)
    band_y = CLICK_BAND_PT / max(y_factor, 1e-9)
    for strip in band_rects(coords, band_x, band_y):
        canvas.create_rectangle(*strip, fill=color, stipple=CLICK_BAND_STIPPLE, outline="", width=0, tags=tuple(tags))
