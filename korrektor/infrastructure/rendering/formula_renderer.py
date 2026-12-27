r"""One Blattwerk formula (``$…$`` or ``$$…$$``) as a picture for a line of text.

The Erwartungshorizont shows Blattwerk's formulas inside the running text. They are
set by matplotlib's mathtext with the same settings as the formulas in comments
(``MATHTEXT_RC``, also used by ``mark_renderer``), so Korrektor has one look for
formulas and needs neither LaTeX nor a browser.

What the picture must fit into a line is its size *and* its ``depth_px``, the part
below the baseline; the text view aligns it (bw-gui ``InlineImage``).

``$$`` is set inside the line like ``$``, because the points follow in the same
line. Its fractions get the large (display) form, as on the printed sheet.

Blattwerk prints with MathJax, which knows more LaTeX than mathtext.
``mathtext_source`` translates the common differences (``\le``, ``\tfrac``,
``\frac12``, ``\sqrt2``, ``\bigl`` …).
GRENZE: environments (``\begin{…}``: matrices, aligned) and rare commands are not
supported by mathtext; ``render_formula`` returns ``None`` and the view shows the
source as typed, so nothing is lost.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from PIL import Image, ImageColor

from korrektor.infrastructure.rendering.matplotlib_loader import MATHTEXT_RC, matplotlib_kit

_OVERSAMPLING = 4
"""Formulas are drawn this much larger and scaled down: smoother at text size, baseline exact to a fraction of a pixel."""

_COMMAND = re.compile(r"\\[A-Za-z]+")
_TOKEN = re.compile(r"\\[A-Za-z]+|\\.|.")
_SHORT_FRACTION = re.compile(r"(\\[dt]?frac)\s*([0-9A-Za-z])\s*([0-9A-Za-z])")
_SHORT_ROOT = re.compile(r"\\sqrt\s*([0-9A-Za-z])")
_MATHTEXT_COMMANDS = {
    r"\le": r"\leq",
    r"\ge": r"\geq",
    r"\implies": r"\Longrightarrow",
    r"\iff": r"\Longleftrightarrow",
    r"\tfrac": r"\frac",
    r"\lvert": "|",
    r"\rvert": "|",
    r"\lVert": r"\|",
    r"\rVert": r"\|",
    # Pure size and style hints: the formula reads the same without them.
    **{rf"\{size}{side}": "" for size in ("big", "Big", "bigg", "Bigg") for side in ("", "l", "r", "m")},
    **dict.fromkeys((r"\displaystyle", r"\textstyle", r"\limits", r"\nolimits"), ""),
}
"""LaTeX commands mathtext does not know -> what it draws instead."""


@dataclass(frozen=True, slots=True)
class RenderedFormula:
    """A set formula: transparent PNG, its size and how far it reaches below the baseline (negative: ends above it)."""

    png: bytes
    width_px: int
    height_px: int
    depth_px: int


def mathtext_source(source: str) -> str:
    r"""Blattwerk's formula source as one mathtext expression ``$…$``.

    Strips the delimiters, joins lines, translates the commands of
    ``_MATHTEXT_COMMANDS`` and the short forms ``\frac12`` and ``\sqrt2``. In a
    ``$$`` formula the outermost fractions become ``\dfrac``; one inside braces
    (exponent, root, another fraction) and ``\tfrac`` stay small, as in LaTeX.

    Args:
        source: The formula with its delimiters, exactly as the manifest has it.

    Returns:
        The expression for matplotlib, always between single ``$``.
    """
    text = source.strip()
    display = len(text) >= 4 and text.startswith("$$") and text.endswith("$$")
    if display:
        text = text[2:-2]
    elif len(text) >= 2 and text.startswith("$") and text.endswith("$"):
        text = text[1:-1]
    text = _SHORT_FRACTION.sub(r"\1{\2}{\3}", " ".join(text.split()))
    text = _SHORT_ROOT.sub(r"\\sqrt{\1}", text)
    if display:  # before the translation, which turns \tfrac into \frac
        text = _with_large_fractions(text)
    return f"${_COMMAND.sub(lambda match: _MATHTEXT_COMMANDS.get(match[0], match[0]), text)}$"


def _with_large_fractions(text: str) -> str:
    r"""``\frac`` outside all braces as ``\dfrac`` (escaped braces ``\{`` do not count)."""
    parts = []
    depth = 0
    for token in _TOKEN.findall(text):
        depth += {"{": 1, "}": -1}.get(token, 0)
        parts.append(r"\dfrac" if token == r"\frac" and depth == 0 else token)
    return "".join(parts)


@lru_cache(maxsize=512)
def render_formula(source: str, em_px: float, color_hex: str) -> RenderedFormula | None:
    """Set ``source`` for text of ``em_px`` pixels font size in ``color_hex``; cached.

    Args:
        source: The formula with its ``$`` or ``$$`` delimiters.
        em_px: Font size of the surrounding text in screen pixels.
        color_hex: Text colour, ``#rrggbb``.

    Returns:
        The picture, or ``None`` if mathtext cannot set the formula or it has no ink.
    """
    kit = matplotlib_kit()
    with kit.matplotlib.rc_context(MATHTEXT_RC):
        try:
            # 72 dpi: one point is one pixel, so the size is given in pixels.
            parsed = kit.MathTextParser("agg").parse(
                mathtext_source(source), dpi=72, prop=kit.FontProperties(size=em_px * _OVERSAMPLING)
            )
        except ValueError:  # mathtext's one error for everything it cannot parse
            return None
    ink = Image.fromarray(np.asarray(parsed.image))
    box = ink.getbbox()
    if box is None:
        return None
    # matplotlib leaves one empty pixel row between the reported depth and the baseline.
    baseline = ink.height - parsed.depth - 1
    return _picture(ink.crop(box), round(baseline - box[1]), color_hex)


def _picture(ink: Image.Image, ascent: int, color_hex: str) -> RenderedFormula:
    """Scale the oversampled ``ink`` (its baseline ``ascent`` rows below its top) down and colour it.

    The top is padded so that the baseline falls exactly between two pixel rows
    of the result; one column on each side keeps the smoothed edges.
    """
    step = _OVERSAMPLING
    above = -(-max(0, ascent) // step)
    top = above * step - ascent
    height = -(-(top + ink.height) // step)
    width = -(-ink.width // step) + 2
    canvas = Image.new("L", (width * step, height * step))
    canvas.paste(ink, (step, top))
    alpha = canvas.resize((width, height), Image.Resampling.BOX)
    image = Image.new("RGBA", alpha.size, (*ImageColor.getrgb(color_hex)[:3], 0))
    image.putalpha(alpha)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return RenderedFormula(buffer.getvalue(), width, height, height - above)
