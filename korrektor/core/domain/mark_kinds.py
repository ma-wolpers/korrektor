"""The kinds of correction marks (``PdfAnnotation.annotation_type``)."""

from __future__ import annotations

from enum import StrEnum


class MarkKind(StrEnum):
    """What a mark is; the value is what the exam JSON holds.

    A ``StrEnum``, so a raw value from a file compares equal. A value this version does
    not know is kept and drawn like an unknown symbol, never dropped.
    """

    SYMBOL = "symbol"
    """A symbol or shape of the catalog (`mark_symbols`), named by ``content``."""
    TEXT = "text"
    """A text on the page: typed by somebody, or a value inserted by Korrektor (``live_value``)."""
    INK = "ink"
    """A freehand stroke; its points are its geometry (`mark_geometry.InkPath`)."""
