r"""LaTeX formulas as matplotlib's mathtext writes them (pure) - the one formula language of Korrektor.

Formulas come from the Blattwerk exam (Erwartungshorizont) and from comments the
teacher types. Both are set by matplotlib's mathtext, which knows less LaTeX than
Blattwerk's MathJax. ``mathtext_source`` translates the common differences
(``\le``, ``\tfrac``, ``\frac12``, ``\sqrt2``, ``\bigl`` …) and the German decimal comma (``2,5``) for one formula,
``mathtext_comment`` for every formula in a text.

``pdf_mark_fingerprint`` uses the translation too: a comment that is drawn
differently because of it gets a new digest, so its PDF is written again.

GRENZE: environments (``\begin{…}``: matrices, aligned) and rare commands do not
exist in mathtext; they pass through unchanged and the renderers show the source.

GRENZE(dezimalkomma): ``(2,5)`` can be a number or a point; it is read as the number.
A list or point keeps its gap when typed with a space (``(2, 5)``) or ``;``/``|``.
"""

from __future__ import annotations

import re

_FORMULA = re.compile(r"(?<!\\)\$\$(?!\$).+?(?<!\\)\$\$|(?<!\\)\$[^$].*?(?<!\\)\$")
_LINE_BREAK = re.compile(r"\s*\n\s*")
_COMMAND = re.compile(r"\\[A-Za-z]+")
_TOKEN = re.compile(r"\\[A-Za-z]+|\\.|.")
_SHORT_FRACTION = re.compile(r"(\\[dt]?frac)\s*([0-9A-Za-z])\s*([0-9A-Za-z])")
_SHORT_ROOT = re.compile(r"\\sqrt\s*([0-9A-Za-z])")
_DECIMAL_COMMA = re.compile(r"(?<![0-9_^])(?<![0-9],)([0-9]+),([0-9]+)(?![0-9]|,[0-9])")
r"""One comma directly between digits; not a list (``1,2,3``) and not after an index or exponent (``x_1,2``)."""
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


def mathtext_source(source: str) -> str:
    r"""One formula as one mathtext expression ``$…$``.

    Strips the delimiters, joins lines, translates the commands of
    ``_MATHTEXT_COMMANDS`` and the short forms ``\frac12`` and ``\sqrt2``. A decimal
    comma becomes ``{,}``, because mathtext sets a gap after a plain comma. In a
    ``$$`` formula the outermost fractions become ``\dfrac``; one inside braces
    (exponent, root, another fraction) and ``\tfrac`` stay small, as in LaTeX.

    Args:
        source: The formula with its ``$`` or ``$$`` delimiters.

    Returns:
        The expression for matplotlib, always between single ``$``.
    """
    text = source.strip()
    display = len(text) >= 4 and text.startswith("$$") and text.endswith("$$")
    if display:
        text = text[2:-2]
    elif len(text) >= 2 and text.startswith("$") and text.endswith("$"):
        text = text[1:-1]
    text = _SHORT_FRACTION.sub(r"\1{\2}{\3}", _LINE_BREAK.sub(" ", text))
    text = _SHORT_ROOT.sub(r"\\sqrt{\1}", text)
    text = _DECIMAL_COMMA.sub(r"\1{,}\2", text)
    if display:  # before the translation, which turns \tfrac into \frac
        text = _with_large_fractions(text)
    return f"${_COMMAND.sub(lambda match: _MATHTEXT_COMMANDS.get(match[0], match[0]), text)}$"


def mathtext_comment(text: str) -> str:
    r"""``text`` with every formula in it (``$…$``, ``$$…$$``) translated by ``mathtext_source``.

    Everything outside the formulas, an escaped ``\$`` and a ``$`` without a
    partner in its line stay as typed. A comment that needs no translation comes
    back unchanged.
    """
    return _FORMULA.sub(lambda match: mathtext_source(match[0]), text)


def _with_large_fractions(text: str) -> str:
    r"""``\frac`` outside all braces as ``\dfrac`` (escaped braces ``\{`` do not count)."""
    parts = []
    depth = 0
    for token in _TOKEN.findall(text):
        depth += {"{": 1, "}": -1}.get(token, 0)
        parts.append(r"\dfrac" if token == r"\frac" and depth == 0 else token)
    return "".join(parts)
