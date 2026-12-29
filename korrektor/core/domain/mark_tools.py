"""What a click on the page does: set a catalog symbol, a freehand stroke or a text, or select (pure).

The tool bar, its keys and the canvas work with tools, so nobody has to pretend that a text is
a symbol. A symbol's tool is derived from the catalog (`mark_symbols`), never written down twice.
The current tool is a value, not a key: a text tool can carry the words it sets (`text_tool`).

`TOOL_GROUPS` is the one place that says which tools look alike and belong together, and in which
order. It is not a field of the symbol catalog: the catalog's order is also that of the legend.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace

from korrektor.core.domain.mark_geometry import InkPath
from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.mark_symbols import MARK_SYMBOLS, SYMBOL_BY_CONTENT, Resize


@dataclass(frozen=True)
class MarkTool:
    """A tool that makes a mark.

    Attributes:
        key: Its name in code and tests; for a symbol the symbol's ``key``.
        kind: What it makes.
        content: ``PdfAnnotation.content`` of the new mark; empty for a stroke and for a text the user is to type.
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


@dataclass(frozen=True)
class SelectTool:
    """Selects marks. It is no `MarkTool` because it makes nothing: ``kind`` is ``None``."""

    key: str = "select"
    label: str = "Auswählen"
    shortcut: str = "v"
    kind: None = None


Tool = MarkTool | SelectTool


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

SELECT_TOOL = SelectTool()
TOOLS: tuple[Tool, ...] = (SELECT_TOOL, *MARK_TOOLS)
"""Every tool there is, each with a key of its own."""
TOOL_BY_KEY: dict[str, Tool] = {tool.key: tool for tool in TOOLS}


def text_tool(content: str) -> MarkTool:
    """A tool that sets this text at once, without typing."""
    return replace(TEXT_TOOL, content=content)


@dataclass(frozen=True)
class ToolGroup:
    """Tools that look alike and share a place on the tool bar, in the order they are shown."""

    key: str
    label: str
    tools: tuple[Tool, ...]


def _group(key: str, label: str, *tool_keys: str) -> ToolGroup:
    """A group from the keys of its tools."""
    return ToolGroup(key, label, tuple(TOOL_BY_KEY[tool_key] for tool_key in tool_keys))


RATING_GROUP = _group("rate", "Bewerten", "check", "wrong", "partial", "consequential", "useless")
"""The signs used all the time: each has a fixed place of its own on the bar."""

TOOL_GROUPS: tuple[ToolGroup, ...] = (
    RATING_GROUP,
    _group("select", "Auswählen", "select"),
    _group("text", "Text", "text"),
    _group("strokes", "Anstreichen", "highlight", "underline", "strike", "wavy"),
    _group("hints", "Hinweise", "hint", "question", "gap", "jargon", "example"),
    _group("arrows", "Pfeile", "arrow_straight", "arrow_curved", "swap_h", "swap_v", "circular"),
    _group("shapes", "Formen", "frame", "circle", "bracket", "ink"),
    _group("emojis", "Emojis", "smile", "sad", "shocked", "heart"),
)
"""Every tool in exactly one group (`tests/test_mark_tools.py`)."""
