"""Catalog of correction symbols (palette, keyboard shortcuts, drawing kind).

A symbol mark is stored as ``PdfAnnotation(annotation_type="symbol", content=...)``;
``content`` is the symbol's identity in the exam JSON. Symbols that have always been
Unicode glyphs keep their glyph as ``content`` ("✓", "↻" …), so existing exams load
unchanged. Symbols that are drawn as shapes use ``"sym:<key>"``.

``content`` values that are not in this catalog (e.g. △, the "Teilrichtig" of
old exams; today's is the drawn ``sym:partial``) are still shown and exported: the renderer draws them as plain glyph text.

``shortcut`` is the canonical ``KeySpec`` character: a lowercase letter means the
key without Shift, an uppercase letter means Shift + that key (bw-gui matches
letters by Shift, never by CapsLock), so ``"t"`` and ``"T"`` are different shortcuts.

``drawing``: ``"glyph"`` = the content string in its font (Segoe UI Semibold / Segoe UI Symbol, see
``korrektor/infrastructure/rendering/mark_fonts.py``); ``"combo"`` =
the same characters set tightly, ink to ink (``mark_shapes.draw_combo``); ``"drawn"`` =
a shape from ``korrektor/infrastructure/rendering/mark_shapes.py`` (keyed by ``key``).

``scale`` multiplies the symbol's size so that every symbol shows about as big as the
former on-screen ✗ (glyphs differ in size within and between fonts - see ``mark_fonts``);
measured, see ``tests/test_mark_renderer.py::test_symbols_have_the_former_on_screen_size``.
``combo_gap_em`` is the ink-to-ink gap of a ``"combo"`` (negative = slight overlap).
``description`` explains the symbol to students (``DESCRIPTIONS``). Only a sign with one fixed
meaning has one, and only those appear in the evaluation's symbol overview and in the exported
symbol legend (`symbol_usage`): what a frame, a line or a plain arrow says depends on where it is.

``resize`` says what the user can drag besides the size (`Resize`); ``default_width_em``,
``default_height_em`` and ``default_rotation_deg`` are the extent and angle of a mark that is
placed with a plain click (`mark_geometry.geometry_for`, `new_mark`).

``highlights`` marks the highlighter: it is drawn in a light tint that multiplies with the page
and lies below every other mark (`is_highlight`, `mark_order.bottom_to_top`).
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum

from korrektor.core.domain.mark_kinds import MarkKind


class Resize(StrEnum):
    """How a symbol is resized."""

    SCALE = "scale"
    """As a whole, proportions stay: it only has a size."""
    LENGTH = "length"
    """A line: its two ends are dragged, the size is its thickness."""
    BOX = "box"
    """A shape: width and height are dragged freely, the size is its line width."""


@dataclass(frozen=True)
class MarkSymbol:
    """One palette entry."""

    key: str
    content: str
    label: str
    shortcut: str
    drawing: str
    scale: float = 1.0
    combo_gap_em: float = 0.07
    description: str = ""
    resize: Resize = Resize.SCALE
    default_width_em: float = 0.0
    default_height_em: float = 0.0
    default_rotation_deg: float = 0.0
    highlights: bool = False


_PALETTE: tuple[MarkSymbol, ...] = (
    MarkSymbol("check", "✓", "Richtig", "r", "glyph", 0.96),
    MarkSymbol("wrong", "✗", "Falsch", "f", "glyph", 0.88),
    # Tick whose long stroke is crossed: half right, half wrong. (✓) stays "Folgerichtig",
    # as in the NRW list of correction marks for mathematics (user decision 2026-12-27).
    MarkSymbol("partial", "sym:partial", "Teilrichtig", "a", "drawn", 0.96),
    MarkSymbol("consequential", "(✓)", "Folgerichtig", "g", "combo"),
    # Formerly "Folgefehler"; same glyph, so existing ↻ marks keep their look.
    MarkSymbol("circular", "↻", "Zirkelschluss", "z", "glyph", 1.17),
    MarkSymbol("swap_h", "⇄", "Vertauschung horizontal", "t", "glyph", 0.83),
    MarkSymbol("swap_v", "⇅", "Vertauschung vertikal", "T", "glyph", 0.89),
    MarkSymbol("hint", "!", "Hinweis", "h", "glyph"),
    MarkSymbol("question", "?", "Unklar", "u", "glyph"),
    MarkSymbol("gap", "[…]", "Hier fehlt etwas", "l", "glyph", 0.84),
    MarkSymbol("useless", "✓∅", "Stimmt, hilft aber nicht", "n", "combo", combo_gap_em=-0.04),
    MarkSymbol("jargon", "sym:jargon", "Fachsprache", "s", "drawn", 0.84),
    MarkSymbol("arrow_curved", "sym:arrow_curved", "Gebogener Pfeil", "b", "drawn", 0.86),
    MarkSymbol("arrow_straight", "sym:arrow_straight", "Gerader Pfeil", "p", "drawn", resize=Resize.LENGTH, default_width_em=1.4),
    MarkSymbol("example", "sym:example", "Beispiel ist kein Beweis", "e", "drawn", 0.92),
    # A plain click still sets the slanted stroke across a word: 2 em to the right, 0.75 em up.
    MarkSymbol("strike", "sym:strike", "Durchstreichen", "d", "drawn", resize=Resize.LENGTH, default_width_em=2.136, default_rotation_deg=20.56),
    MarkSymbol("wavy", "sym:wavy", "Wellenlinie (Form/Schreibweise)", "w", "drawn", resize=Resize.LENGTH, default_width_em=2.4),
    MarkSymbol("smile", "sym:smile", "Lächeln", "L", "drawn", 0.79),
    MarkSymbol("sad", "sym:sad", "Traurig", "U", "drawn", 0.79),
    MarkSymbol("shocked", "sym:shocked", "Schockiert", "o", "drawn", 0.79),
    MarkSymbol("heart", "sym:heart", "Herz", "H", "drawn", 0.79),
    MarkSymbol("highlight", "sym:highlight", "Textmarker", "m", "drawn", resize=Resize.BOX, default_width_em=5.0, default_height_em=1.2, highlights=True),
    MarkSymbol("frame", "sym:frame", "Rahmen", "R", "drawn", resize=Resize.BOX, default_width_em=4.0, default_height_em=1.6),
    MarkSymbol("circle", "sym:circle", "Kreis", "K", "drawn", resize=Resize.BOX, default_width_em=2.0, default_height_em=2.0),
    MarkSymbol("underline", "sym:underline", "Unterstreichen", "D", "drawn", resize=Resize.LENGTH, default_width_em=2.4),
    # Drawn level with its ends up; drawn from top to bottom it is a "{" in the left margin.
    MarkSymbol("bracket", "sym:bracket", "Randklammer", "c", "drawn", resize=Resize.LENGTH, default_width_em=3.0, default_rotation_deg=270.0),
)

# What a sign with a fixed meaning says, for students (symbol overview and symbol legend export).
# Not here (user decision 2026-12-29): strokes, frames and arrows that only point somewhere.
DESCRIPTIONS: dict[str, str] = {
    "check": "Dieser Schritt ist richtig.",
    "wrong": "Hier ist ein Fehler.",
    "partial": "Ein Teil davon ist richtig, ein Teil fehlt oder ist falsch.",
    "consequential": "Mit einem früheren Fehler richtig weitergearbeitet – dieser Schritt zählt.",
    "circular": "Die Begründung setzt schon voraus, was gezeigt werden soll.",
    "swap_h": "Hier wurde etwas vertauscht (z. B. Reihenfolge oder Zuordnung nebeneinander).",
    "swap_v": "Hier wurde etwas vertauscht (z. B. übereinanderstehende Teile).",
    "hint": "Achtung – hier lohnt sich ein genauer Blick.",
    "question": "Hier ist nicht nachvollziehbar, was gemeint ist.",
    "gap": "Ein Schritt, eine Begründung oder eine Angabe fehlt.",
    "useless": "Die Aussage stimmt, bringt die Lösung aber nicht weiter.",
    "jargon": "Hier fehlt der Fachbegriff oder eine fachlich genaue Formulierung.",
    "example": "Ein Beispiel ist keine Begründung und kein Beweis für den allgemeinen Fall.",
    "wavy": "Formaler Fehler: Schreibweise, Notation oder Form stimmt nicht.",
    "smile": "Schön gemacht!",
    "sad": "Schade – hier wäre mehr drin gewesen.",
    "shocked": "Ups – hier ist etwas gründlich schiefgegangen.",
    "heart": "Besonders gelungen!",
}

MARK_SYMBOLS: tuple[MarkSymbol, ...] = tuple(replace(symbol, description=DESCRIPTIONS.get(symbol.key, "")) for symbol in _PALETTE)

SYMBOL_BY_KEY: dict[str, MarkSymbol] = {symbol.key: symbol for symbol in MARK_SYMBOLS}
SYMBOL_BY_CONTENT: dict[str, MarkSymbol] = {symbol.content: symbol for symbol in MARK_SYMBOLS}
DEFAULT_SYMBOL_KEY = "check"


def is_highlight(kind: str, content: str) -> bool:
    """True for a highlighter mark (``kind`` is a `MarkKind` or the raw ``annotation_type``)."""
    symbol = SYMBOL_BY_CONTENT.get(content) if kind == MarkKind.SYMBOL else None
    return symbol is not None and symbol.highlights


def default_rotation_deg(content: str) -> float:
    """Angle at which the symbol ``content`` is placed by a plain click and shown in palette and legend."""
    symbol = SYMBOL_BY_CONTENT.get(content)
    return symbol.default_rotation_deg if symbol is not None else 0.0
