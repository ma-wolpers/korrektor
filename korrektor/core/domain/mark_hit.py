"""Whether a click means a mark or the page under it (pure).

Most marks are hit anywhere in their turned box. A shape with its own width and height is hit
only at its rim: one sets ticks and writes texts *inside* a frame or on a highlighted line,
and that must not grab the shape. A freehand stroke is hit on and close to its line, not in the
box around it, which can be as large as the page.

Places are given along the mark's own box, from its middle: ``u`` to the right, ``v`` down.

GRENZE(formen-rand): a frame, circle or highlighter is therefore moved at its rim, not in its
middle; one that is hardly larger than its rim is hit everywhere.
"""

from __future__ import annotations

from collections.abc import Sequence

from korrektor.core.domain.mark_ink import distance_to_stroke
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import SYMBOL_BY_CONTENT, SYMBOL_BY_KEY, Resize

_ROUND = SYMBOL_BY_KEY["circle"].content


def is_hit(
    kind: str,
    content: str,
    place: tuple[float, float],
    size: tuple[float, float],
    *,
    margin: float,
    rim: float,
    stroke: Sequence[tuple[float, float]] = (),
) -> bool:
    """True if a click at ``place`` hits the mark.

    Args:
        kind: `MarkKind` or the raw ``annotation_type``.
        content: The mark's content (the symbol's identity).
        place: ``(u, v)`` of the click, see the module docstring.
        size: Width and height of the unturned mark, in the unit of ``place``.
        margin: How far outside its box a mark is still hit.
        rim: How far inside its edge a shape, and how far beside its line a stroke is still hit.
        stroke: The points of a freehand stroke, measured like ``place``.
    """
    if kind == MarkKind.INK:
        return distance_to_stroke(place, stroke) <= rim
    symbol = SYMBOL_BY_CONTENT.get(content) if kind == MarkKind.SYMBOL else None
    within = _in_ellipse if symbol is not None and symbol.content == _ROUND else _in_rectangle
    if not within(place, size, margin):
        return False
    return symbol is None or symbol.resize is not Resize.BOX or not within(place, size, -rim)


def _in_rectangle(place: tuple[float, float], size: tuple[float, float], more: float) -> bool:
    """Inside the box that is ``more`` larger on every side (negative: smaller)."""
    return abs(place[0]) <= size[0] / 2.0 + more and abs(place[1]) <= size[1] / 2.0 + more


def _in_ellipse(place: tuple[float, float], size: tuple[float, float], more: float) -> bool:
    """Inside the ellipse in that box; nothing is inside one without an extent."""
    a, b = size[0] / 2.0 + more, size[1] / 2.0 + more
    return a > 0 and b > 0 and (place[0] / a) ** 2 + (place[1] / b) ** 2 <= 1.0
