"""What a click on the page can set: every catalog symbol, a freehand stroke, and text (pure).

The palette, its keys and the canvas work with tools, so nobody has to pretend that a text is
a symbol. A symbol's tool is derived from the catalog (`mark_symbols`), never written down twice.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from korrektor.core.domain.mark_geometry import InkPath
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import MARK_SYMBOLS, SYMBOL_BY_CONTENT, Resize


@dataclass(frozen=True)
class MarkTool:
    """One button of the palette.

    Attributes:
        key: Its name in code and tests; for a symbol the symbol's ``key``.
        kind: What it makes.
        content: ``PdfAnnotation.content`` of the new mark; empty for a text or stroke, which the user makes.
        label: Its name for the user.
        shortcut: ``KeySpec`` character as in the symbol catalog (uppercase = with Shift).
        icon: What is drawn on the button: a content like a symbol's, or a sample stroke.
    """

    key: str
    kind: MarkKind
    content: str
    label: str
    shortcut: str
    icon: str | InkPath

    @property
    def resize(self) -> Resize:
        """How the new mark is resized; `Resize.SCALE` for everything that is not a symbol."""
        return SYMBOL_BY_CONTENT[self.content].resize if self.kind is MarkKind.SYMBOL else Resize.SCALE

    @property
    def draws(self) -> bool:
        """True for what is drawn or written on the page, False for a finished sign that is set."""
        return self.kind is not MarkKind.SYMBOL or self.resize is not Resize.SCALE


_SCRIBBLE = InkPath(tuple(
    (round(step * 0.5 - 13.0 - 3.0 * math.sin(step * 0.4), 2), round(-5.0 * math.cos(step * 0.4), 2)) for step in range(53)
))
"""A few loops, as one tries out a pen."""

INK_TOOL = MarkTool("ink", MarkKind.INK, "", "Freihand", "F", _SCRIBBLE)
TEXT_TOOL = MarkTool("text", MarkKind.TEXT, "", "Text schreiben", "k", "Abc")

MARK_TOOLS: tuple[MarkTool, ...] = (
    *(MarkTool(symbol.key, MarkKind.SYMBOL, symbol.content, symbol.label, symbol.shortcut, symbol.content) for symbol in MARK_SYMBOLS),
    INK_TOOL,
    TEXT_TOOL,
)
MARK_TOOL_BY_KEY: dict[str, MarkTool] = {tool.key: tool for tool in MARK_TOOLS}
