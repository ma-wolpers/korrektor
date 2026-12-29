"""The extent a mark has besides its size: length of a line, sides of a box, points of a stroke (pure).

``font_size`` is a mark's size and, for anything drawn, its line width. Some marks have an
extent of their own that the user drags: a line its length, a frame its width and height, a
freehand stroke its points. That is the one field ``PdfAnnotation.geometry``: exactly one of
the three forms below, or ``None`` for marks that only have a size.

Lengths are in PDF points and do **not** depend on ``font_size``: A+ makes a line thicker,
not longer.

Which form a mark has follows from its kind and symbol. `geometry_for` is the only place that
decides it, and ``PdfAnnotation`` calls it whenever one is made. So a line always has a length,
and nobody has to handle "no length yet".
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any, Union

from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import SYMBOL_BY_CONTENT, MarkSymbol, Resize

EM_PER_FONT_SIZE = 96.0 / 72.0
"""PDF points per ``font_size`` point (1 em of a mark).

The former canvas drew marks with a Tk font size in *points*, which Tk turns into pixels at
96 dpi (x 4/3), so on screen they were a third larger than ``font_size``. The user chose that
screen size as the reference. Fixed, not the live DPI: the PDF must look the same everywhere.
"""

Point = tuple[float, float]


@dataclass(frozen=True, slots=True)
class LineExtent:
    """A line from its left to its right end (before turning)."""

    length_pt: float

    def to_dict(self) -> dict[str, Any]:
        """JSON form."""
        return {"length_pt": self.length_pt}


@dataclass(frozen=True, slots=True)
class BoxExtent:
    """A shape with freely chosen width and height (before turning)."""

    width_pt: float
    height_pt: float

    def to_dict(self) -> dict[str, Any]:
        """JSON form."""
        return {"width_pt": self.width_pt, "height_pt": self.height_pt}


@dataclass(frozen=True, slots=True)
class InkPath:
    """A freehand stroke: points relative to the mark's anchor, which is the middle of their bounding box."""

    points_pt: tuple[Point, ...]

    def to_dict(self) -> dict[str, Any]:
        """JSON form."""
        return {"points_pt": [list(point) for point in self.points_pt]}


MarkGeometry = Union[LineExtent, BoxExtent, InkPath]


def geometry_from_dict(raw: Any) -> MarkGeometry | None:
    """Parse the JSON form; ``None`` if there is none or it is unreadable (`geometry_for` then fills it in)."""
    if not isinstance(raw, dict):
        return None
    try:
        if "length_pt" in raw:
            return LineExtent(float(raw["length_pt"]))
        if "width_pt" in raw:
            return BoxExtent(float(raw["width_pt"]), float(raw["height_pt"]))
        if "points_pt" in raw:
            return InkPath(tuple((float(x), float(y)) for x, y in raw["points_pt"]))
    except (KeyError, TypeError, ValueError):
        pass
    return None


def symbol_em_pt(symbol: MarkSymbol | None, font_size: float) -> float:
    """1 em of ``symbol`` in PDF points (``None`` = a symbol that is not in the catalog)."""
    return font_size * EM_PER_FONT_SIZE * (symbol.scale if symbol is not None else 1.0)


def geometry_for(kind: str, content: str, font_size: float, geometry: MarkGeometry | None) -> MarkGeometry | None:
    """The geometry a mark really has: ``geometry`` if it fits the mark, else the standard one of its symbol.

    Args:
        kind: `MarkKind` or the raw ``annotation_type``.
        content: The mark's content (the symbol's identity).
        font_size: The mark's size; the standard extent is a multiple of it.
        geometry: What was given or stored.

    Returns:
        ``None`` for texts and for symbols that only have a size; otherwise always a value.
    """
    if kind == MarkKind.INK:
        return geometry if isinstance(geometry, InkPath) else InkPath(())
    symbol = SYMBOL_BY_CONTENT.get(content) if kind == MarkKind.SYMBOL else None
    if symbol is None or symbol.resize is Resize.SCALE:
        return None
    em = symbol_em_pt(symbol, font_size)
    if symbol.resize is Resize.LENGTH:
        return geometry if isinstance(geometry, LineExtent) else LineExtent(symbol.default_width_em * em)
    return geometry if isinstance(geometry, BoxExtent) else BoxExtent(symbol.default_width_em * em, symbol.default_height_em * em)


def ink_path_around(points: Iterable[Point]) -> tuple[Point, InkPath]:
    """Anchor (middle of the bounding box) and `InkPath` of page points; ``points`` must not be empty."""
    points = list(points)
    xs, ys = [x for x, _y in points], [y for _x, y in points]
    cx, cy = (min(xs) + max(xs)) / 2.0, (min(ys) + max(ys)) / 2.0
    return (cx, cy), InkPath(tuple((round(x - cx, 2), round(y - cy, 2)) for x, y in points))
