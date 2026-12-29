"""The fonts a text can have: keys for the exam file, names for the user (single source, pure).

Which font file a key means, and what is shown where that file is missing, is decided by
``infrastructure/rendering/mark_fonts.py``.
"""

from __future__ import annotations

STANDARD_TEXT_FONT = ""
"""Key of the font every text had before one could choose; it is not written into the exam file."""

TEXT_FONTS: dict[str, str] = {
    STANDARD_TEXT_FONT: "Segoe UI",
    "arial": "Arial",
    "calibri": "Calibri",
    "times": "Times New Roman",
    "georgia": "Georgia",
    "comic": "Comic Sans",
    "segoe_print": "Segoe Print",
    "ink_free": "Ink Free",
}
"""Key -> name, in the order the user sees."""


def text_font_name(key: str) -> str:
    """Name of the font; a key of a newer Korrektor stands for itself."""
    return TEXT_FONTS.get(key, key)


def offered_text_font(raw: object) -> str:
    """The key ``raw`` if the user can choose it, else `STANDARD_TEXT_FONT`."""
    return raw if isinstance(raw, str) and raw in TEXT_FONTS else STANDARD_TEXT_FONT
