"""What a click on the page can set: every catalog symbol, and text (pure).

The palette, its keys and the canvas work with tools, so nobody has to pretend that a text is
a symbol. A symbol's tool is derived from the catalog (`mark_symbols`), never written down twice.
"""

from __future__ import annotations

from dataclasses import dataclass

from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import MARK_SYMBOLS, SYMBOL_BY_CONTENT, Resize


@dataclass(frozen=True)
class MarkTool:
    """One button of the palette.

    Attributes:
        key: Its name in code and tests; for a symbol the symbol's ``key``.
        kind: What it makes.
        content: ``PdfAnnotation.content`` of the new mark; empty for a text, which is typed.
        label: Its name for the user.
        shortcut: ``KeySpec`` character as in the symbol catalog (uppercase = with Shift).
        icon: The content that is drawn on the button.
    """

    key: str
    kind: MarkKind
    content: str
    label: str
    shortcut: str
    icon: str

    @property
    def resize(self) -> Resize:
        """How the new mark is resized; `Resize.SCALE` for everything that is not a symbol."""
        return SYMBOL_BY_CONTENT[self.content].resize if self.kind is MarkKind.SYMBOL else Resize.SCALE

    @property
    def draws(self) -> bool:
        """True for what is drawn or written on the page, False for a finished sign that is set."""
        return self.kind is not MarkKind.SYMBOL or self.resize is not Resize.SCALE


TEXT_TOOL = MarkTool("text", MarkKind.TEXT, "", "Text schreiben", "k", "Abc")

MARK_TOOLS: tuple[MarkTool, ...] = (
    *(MarkTool(symbol.key, MarkKind.SYMBOL, symbol.content, symbol.label, symbol.shortcut, symbol.content) for symbol in MARK_SYMBOLS),
    TEXT_TOOL,
)
MARK_TOOL_BY_KEY: dict[str, MarkTool] = {tool.key: tool for tool in MARK_TOOLS}
