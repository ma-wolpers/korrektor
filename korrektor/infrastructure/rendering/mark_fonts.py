"""Fonts of the correction marks: Segoe UI Semibold for letters, Segoe UI Symbol for symbol glyphs.

User decision (2026-10-15): the marks should look like the former canvas preview, which
used Windows' Segoe UI (DejaVu Sans Bold looked too wide and angular) - in Semibold, and
the symbol glyphs (✓ ✗ ↻ ⇄ ⇅ ∅ …) in the normal weight of Segoe UI Symbol, where Windows
used to find them. Segoe exists on Windows only; elsewhere (or if the files are missing)
both fall back to matplotlib's bundled DejaVu Sans Bold, which covers every glyph.

Choice per character: the letter font if it has the glyph, else the symbol font, else
DejaVu (``font_for_char``); a whole string uses the first font that covers all of it
(``font_for_text``), so "[…]" stays in one font.

Whether a font has a glyph is read from its character map (``cmap`` via fontTools,
``_font_cmap``, once per font, ~0.02 s), not through matplotlib's ``FT2Font``: the
marker palette draws its symbols while the window is built, and importing
matplotlib there cost ~0.2 s at every start (measured 2026-12-27). matplotlib is
loaded only where Segoe is missing, for the DejaVu path (``fallback_font_path``,
``matplotlib_loader``). Importing this module stays cheap.
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from bw_gui.files import query

from korrektor.infrastructure.rendering.matplotlib_loader import matplotlib_kit

_WINDOWS_FONTS = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


@lru_cache(maxsize=None)
def fallback_font_path() -> str:
    """matplotlib's bundled DejaVu Sans Bold, which covers every glyph (loads matplotlib)."""
    return os.path.join(matplotlib_kit().matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans-Bold.ttf")


def _existing(path: Path) -> str | None:
    """``str(path)`` if the font file exists, else ``None``."""
    return str(path) if query.is_file(path) else None


_SEGOE_TEXT = _existing(_WINDOWS_FONTS / "seguisb.ttf")
_SEGOE_SYMBOL = _existing(_WINDOWS_FONTS / "seguisym.ttf")
# The fallback is looked up only where a Segoe file is missing (not on Windows).
TEXT_FONT_PATH = _SEGOE_TEXT or fallback_font_path()
SYMBOL_FONT_PATH = _SEGOE_SYMBOL or fallback_font_path()
USES_SEGOE = _SEGOE_TEXT is not None and _SEGOE_SYMBOL is not None


@lru_cache(maxsize=None)
def _font_cmap(font_path: str) -> frozenset[int]:
    """Code points ``font_path`` maps to a glyph (its best Unicode ``cmap``; empty without one).

    Read once per font with fontTools; ``lazy=True`` parses only the tables asked for,
    and the context manager closes the file again.
    """
    from fontTools.ttLib import TTFont

    with TTFont(font_path, lazy=True) as font:
        return frozenset(font.getBestCmap() or {})


@lru_cache(maxsize=None)
def text_font_family() -> str:
    """The family name under which Tk knows the letter font ("Segoe UI Semibold")."""
    from fontTools.ttLib import TTFont

    with TTFont(TEXT_FONT_PATH, lazy=True) as font:
        return font["name"].getDebugName(1) or ""


def _has_glyph(font_path: str, char: str) -> bool:
    """True if ``font_path`` contains a glyph for ``char`` (same answer as FreeType's char index)."""
    return ord(char) in _font_cmap(font_path)


def font_for_char(char: str) -> str:
    """Letter font, else symbol font, else DejaVu - the first that has ``char``."""
    for path in (TEXT_FONT_PATH, SYMBOL_FONT_PATH):
        if _has_glyph(path, char):
            return path
    return fallback_font_path()


def font_for_text(text: str) -> str:
    """The first of letter font, symbol font, DejaVu that covers every character of ``text``."""
    for path in (TEXT_FONT_PATH, SYMBOL_FONT_PATH):
        if all(_has_glyph(path, char) for char in text if not char.isspace()):
            return path
    return fallback_font_path()
