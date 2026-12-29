"""The colours of correction marks: names for the user, values for the exam file (single source)."""

from __future__ import annotations

MARK_COLORS: dict[str, str] = {
    "Rot": "#d62828",
    "Pink": "#ff4fa3",
    "Blau": "#1d4ed8",
    "Grün": "#2a9d8f",
    "Orange": "#f77f00",
    "Gelb": "#facc15",
    "Violett": "#7b2cbf",
    "Schwarz": "#111111",
}
"""Colour name -> ``#rrggbb``, in the order the user sees."""

DEFAULT_MARK_COLOR_NAME = "Rot"
DEFAULT_MARK_COLOR = MARK_COLORS[DEFAULT_MARK_COLOR_NAME]

PAPER_COLOR = "#ffffff"
"""The page behind a text while it is typed, and the light background a text can have (``PdfAnnotation.text_paper``)."""

TEXT_PAPER_OPACITY = 0.85
"""How much the light background covers: the text is easy to read, and writing below it can still be made out."""

HIGHLIGHT_STRENGTH = 0.45
"""How much of its colour a highlighter leaves on white paper; black writing under it keeps a contrast of at least 6.9."""


def highlight_tint(color_hex: str) -> str:
    """The light tint in which a highlighter of ``color_hex`` is drawn (it multiplies with the page below)."""
    channels = (int(normalized_mark_color(color_hex)[start:start + 2], 16) for start in (1, 3, 5))
    return "#" + "".join(f"{round(255 - (255 - channel) * HIGHLIGHT_STRENGTH):02x}" for channel in channels)


def normalized_mark_color(raw: object) -> str:
    """``raw`` as lower-case ``#rrggbb``; anything else becomes `DEFAULT_MARK_COLOR`."""
    value = str(raw or "").strip().lower()
    return value if len(value) == 7 and value.startswith("#") else DEFAULT_MARK_COLOR


def mark_color_name(raw: object) -> str:
    """Name of the colour ``raw``; `DEFAULT_MARK_COLOR_NAME` for a colour that is not in `MARK_COLORS`."""
    value = normalized_mark_color(raw)
    return next((name for name, color in MARK_COLORS.items() if color == value), DEFAULT_MARK_COLOR_NAME)


def offered_mark_color(raw: object) -> str:
    """The colour ``raw`` if the user can choose it, else `DEFAULT_MARK_COLOR`."""
    return MARK_COLORS[mark_color_name(raw)]


def mark_color(name: str) -> str:
    """Colour called ``name``; `DEFAULT_MARK_COLOR` for an unknown name."""
    return MARK_COLORS.get(name, DEFAULT_MARK_COLOR)
