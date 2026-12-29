"""From a pointer's way to a freehand stroke, and whether a click lies on one (pure).

A mouse reports far more points than the stroke needs. `drawn_stroke` keeps only those that
matter: every point left out lies at most `TOLERANCE_PT` beside the kept line, less than a
tenth of a millimetre on paper.
"""

from __future__ import annotations

import math
from collections.abc import Sequence

from korrektor.core.domain.mark_geometry import InkPath, Point, ink_path_around

TOLERANCE_PT = 0.25


def drawn_stroke(points: Sequence[Point]) -> tuple[Point, InkPath]:
    """Anchor and path of the stroke through these page points (at least one); superfluous points are left out."""
    return ink_path_around(simplified(points, TOLERANCE_PT))


def simplified(points: Sequence[Point], tolerance: float) -> list[Point]:
    """The points without those that lie at most ``tolerance`` beside the line of the others (Ramer-Douglas-Peucker).

    First and last point always stay, so a stroke that ends where it began stays closed.
    """
    if len(points) < 3:
        return list(points)
    kept = {0, len(points) - 1}
    open_parts = [(0, len(points) - 1)]
    while open_parts:
        first, last = open_parts.pop()
        between = range(first + 1, last)
        if not between:
            continue
        farthest = max(between, key=lambda index: _distance(points[index], points[first], points[last]))
        if _distance(points[farthest], points[first], points[last]) > tolerance:
            kept.add(farthest)
            open_parts += [(first, farthest), (farthest, last)]
    return [points[index] for index in sorted(kept)]


def distance_to_stroke(place: Point, points: Sequence[Point]) -> float:
    """How far ``place`` lies from the line through ``points``; infinite if there are none."""
    if len(points) == 1:
        return math.dist(place, points[0])
    return min((_distance(place, start, end) for start, end in zip(points, points[1:])), default=math.inf)


def _distance(place: Point, start: Point, end: Point) -> float:
    """Distance from ``place`` to the line segment from ``start`` to ``end``."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = dx * dx + dy * dy
    if not length:
        return math.dist(place, start)
    along = max(0.0, min(1.0, ((place[0] - start[0]) * dx + (place[1] - start[1]) * dy) / length))
    return math.dist(place, (start[0] + along * dx, start[1] + along * dy))
