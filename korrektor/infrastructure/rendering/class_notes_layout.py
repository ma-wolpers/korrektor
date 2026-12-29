"""The notes for the class as lines on the feedback page: wrapped by their real width, so it is known beforehand whether they fit."""

from __future__ import annotations

import os
from functools import lru_cache

from PIL import ImageFont

from korrektor.infrastructure.rendering.matplotlib_loader import matplotlib_kit

FONT_FAMILY = "DejaVu Sans"
FONT_PT = 9.0
LINE_PT = 12.5
"""From one line to the next."""
TITLE_PT = 18.0
"""Height of the block's title."""
_MEASURING_PX = 90


@lru_cache(maxsize=1)
def _measure() -> ImageFont.FreeTypeFont:
    """The font of the page, to measure words in it (matplotlib brings the file)."""
    path = os.path.join(matplotlib_kit().matplotlib.get_data_path(), "fonts", "ttf", "DejaVuSans.ttf")
    return ImageFont.truetype(path, _MEASURING_PX)


def _width_pt(text: str) -> float:
    """Width of ``text`` as it is printed."""
    return _measure().getlength(text) * FONT_PT / _MEASURING_PX


def _wrapped(text: str, width_pt: float) -> list[str]:
    """``text`` in lines no wider than ``width_pt``; a word that is too long for a line is split."""
    lines, line = [], ""
    for word in text.split():
        longer = f"{line} {word}" if line else word
        if _width_pt(longer) <= width_pt:
            line = longer
            continue
        if line:
            lines.append(line)
        while _width_pt(word) > width_pt:
            fits = next(count for count in range(len(word), 0, -1) if count == 1 or _width_pt(word[:count]) <= width_pt)
            lines.append(word[:fits])
            word = word[fits:]
        line = word
    return [*lines, line] if line else lines


@lru_cache(maxsize=32)
def class_note_lines(notes: tuple[tuple[str, str], ...], width_pt: float) -> tuple[str, ...]:
    """All notes one below the other, each beginning with its task code; line breaks of the text stay.

    Args:
        notes: ``(task code, text)`` as in ``StudentResult.class_notes``.
        width_pt: Width of the block on the page.
    """
    return tuple(line for code, text in notes for part in f"{code}: {text}".splitlines() for line in _wrapped(part, width_pt))
