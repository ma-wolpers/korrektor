"""The one place Korrektor loads matplotlib: on first use, with the ``Agg`` backend.

matplotlib (with fontTools and numpy) takes about 0.3 s to import. The renderers
(marks, charts, report, symbol legend) are imported by the GUI and the wiring at
start, so they must not import it at module level; they call ``matplotlib_kit()``
when they actually draw. The GUI calls it once more in idle time
(``bw_gui.runtime.preload_when_idle``), so the first chart or mark usually finds it
loaded. Guard: ``tests/test_public_api.py`` (``korrektor.gui_module`` loads no
matplotlib).

``matplotlib.use("Agg")`` runs here, before anything else of matplotlib is used:
Korrektor never embeds a live matplotlib canvas in Tkinter (rendered PNGs are shown
instead, see ``main_window_evaluation_person.py``), so the non-interactive backend
is always right and no GUI-toolkit backend becomes an accidental dependency.
Formerly ``competency_chart_renderer`` did this at import; with lazy imports the
first user would be random, so it lives in the loader that every user goes through.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from types import ModuleType
from typing import Any

MATHTEXT_RC = {"mathtext.fontset": "dejavusans", "text.usetex": False}
"""matplotlib settings of every formula in Korrektor (comments, Erwartungshorizont): one look, never LaTeX."""


@dataclass(frozen=True)
class MatplotlibKit:
    """The matplotlib names the renderers use, loaded together."""

    matplotlib: ModuleType
    Figure: Any
    FigureCanvasAgg: Any
    FontProperties: Any
    MathTextParser: Any
    PdfPages: Any


@lru_cache(maxsize=1)
def matplotlib_kit() -> MatplotlibKit:
    """Import matplotlib with the ``Agg`` backend once and return the names the renderers need.

    Idempotent and cheap after the first call (cached), so it is also the idle
    preload task.

    Returns:
        The loaded ``MatplotlibKit``.
    """
    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure
    from matplotlib.font_manager import FontProperties
    from matplotlib.mathtext import MathTextParser

    return MatplotlibKit(
        matplotlib=matplotlib,
        Figure=Figure,
        FigureCanvasAgg=FigureCanvasAgg,
        FontProperties=FontProperties,
        MathTextParser=MathTextParser,
        PdfPages=PdfPages,
    )


@lru_cache(maxsize=None)
def _registered_font(path: str) -> str:
    """Make a font file known to matplotlib under a name only Korrektor uses; returns that name.

    Its real family name would not do: matplotlib then picks a file of that family by weight.
    """
    matplotlib_kit()
    from matplotlib.font_manager import FontEntry, fontManager

    name = f"korrektor-{Path(path).stem}"
    fontManager.ttflist.append(FontEntry(fname=path, name=name, style="normal", variant="normal", weight=400, stretch="normal", size="scalable"))
    return name


def font_properties(paths: Sequence[str], size_pt: float) -> Any:
    """``FontProperties`` that take each character from the first of these files that has it (not inside formulas)."""
    return matplotlib_kit().FontProperties(family=[_registered_font(path) for path in paths], size=size_pt)


def thicker(width_pt: float, color: tuple[float, ...]) -> list[Any]:
    """Path effects that draw a line of this width around the letters, in their own colour."""
    matplotlib_kit()
    from matplotlib.patheffects import Normal, Stroke

    return [Stroke(linewidth=width_pt, foreground=color), Normal()]
