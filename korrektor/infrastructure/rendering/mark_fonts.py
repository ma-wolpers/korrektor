"""Fonts of the correction marks: Segoe UI Semibold for letters, Segoe UI Symbol for symbol glyphs.

User decision (2026-10-15): the marks should look like the former canvas preview, which
used Windows' Segoe UI (DejaVu Sans Bold looked too wide and angular) - in Semibold, and
the symbol glyphs (✓ ✗ ↻ ⇄ ⇅ ∅ …) in the normal weight of Segoe UI Symbol, where Windows
used to find them. Segoe exists on Windows only; elsewhere (or if the files are missing)
both fall back to matplotlib's bundled DejaVu Sans Bold, which covers every glyph.

Choice per character: the letter font if it has the glyph, else the symbol font, else
DejaVu (``font_for_char``); a whole string uses the first font that covers all of it
(``font_for_text``), so "[…]" stays in one font.

A **text** can have another letter font (``text_fonts.TEXT_FONTS``, `text_font`). They are used in
bold, because thin red letters are hard to read on handwriting; Ink Free has no bold and gets a
thicker stroke instead. A character the chosen font lacks (Georgia has no →, Ink Free no ≤) comes
from the next font of ``TextFont.paths``. If the file itself is missing on this computer, the
standard font stands in, and `missing_text_fonts` names it, so that nobody writes PDFs unknowingly.

Whether a font has a glyph is read from its character map (``cmap`` via fontTools,
``_font_cmap``, once per font, ~0.02 s), not through matplotlib's ``FT2Font``: the
marker palette draws its symbols while the window is built, and importing
matplotlib there cost ~0.2 s at every start (measured 2026-12-27). matplotlib is
loaded only where Segoe is missing, for the DejaVu path (``fallback_font_path``,
``matplotlib_loader``). Importing this module stays cheap.
"""

from __future__ import annotations

import os
from collections.abc import Iterable
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from bw_gui.files import query

from korrektor.core.domain.mark_kinds import MarkKind
from korrektor.core.domain.model_students import PdfAnnotation
from korrektor.core.domain.text_fonts import STANDARD_TEXT_FONT, text_font_name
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

_TEXT_FONT_FILES = {
    "arial": "arialbd.ttf",
    "calibri": "calibrib.ttf",
    "times": "timesbd.ttf",
    "georgia": "georgiab.ttf",
    "comic": "comicbd.ttf",
    "segoe_print": "segoeprb.ttf",
    "ink_free": "Inkfree.ttf",
}
"""Key of ``TEXT_FONTS`` -> file name; the standard font is ``TEXT_FONT_PATH``."""
_STROKE_EM = {"ink_free": 0.035}
"""Fonts that are too thin: width of the line drawn around their letters."""


@dataclass(frozen=True, slots=True)
class TextFont:
    """A font as texts are drawn in it.

    Attributes:
        paths: Its file, then the files that stand in for characters it lacks.
        stroke_em: Width of a line around the letters that makes a thin font stronger; 0 = none.
    """

    paths: tuple[str, ...]
    stroke_em: float = 0.0

    def lacks(self, char: str) -> bool:
        """True for a character that comes from another file."""
        return not char.isspace() and not _has_glyph(self.paths[0], char)


def _text_font_file(key: str) -> str | None:
    """Path of the font with this key; ``None`` if this computer (or this Korrektor) does not have it."""
    if key == STANDARD_TEXT_FONT:
        return TEXT_FONT_PATH
    name = _TEXT_FONT_FILES.get(key)
    return None if name is None else _existing(_WINDOWS_FONTS / name)


def has_text_font(key: str) -> bool:
    """Whether this computer has the font with this key."""
    return _text_font_file(key) is not None


@lru_cache(maxsize=None)
def text_font(key: str) -> TextFont:
    """The font with this key, or the standard one if it is missing here (loads matplotlib for the last resort)."""
    path = _text_font_file(key)
    paths = dict.fromkeys((path or TEXT_FONT_PATH, TEXT_FONT_PATH, SYMBOL_FONT_PATH, fallback_font_path()))
    return TextFont(tuple(paths), 0.0 if path is None else _STROKE_EM.get(key, 0.0))


def missing_text_fonts(marks: Iterable[PdfAnnotation]) -> list[str]:
    """Names of the fonts these marks ask for and this computer does not have, each once."""
    keys = dict.fromkeys(mark.text_font for mark in marks if mark.annotation_type == MarkKind.TEXT)
    return [text_font_name(key) for key in keys if not has_text_font(key)]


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
def text_font_family(key: str = STANDARD_TEXT_FONT) -> tuple[str, bool]:
    """How Tk knows the font with this key: family name, and whether it is that family's bold ("Segoe UI Semibold", False)."""
    from fontTools.ttLib import TTFont

    with TTFont(text_font(key).paths[0], lazy=True) as font:
        return font["name"].getDebugName(1) or "", bool(font["head"].macStyle & 1)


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
