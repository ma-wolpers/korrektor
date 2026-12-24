from __future__ import annotations

import math
from pathlib import Path

import matplotlib
from bw_gui.files import atomic_write_bytes

matplotlib.use("Agg")  # noqa: E402 - must run before any other matplotlib import/use in this process;
# korrektor never embeds a live matplotlib canvas in Tkinter (a rendered
# PNG is shown instead, see main_window_evaluation_person.py), so a
# non-interactive backend is always correct here and avoids pulling in a
# GUI-toolkit-specific matplotlib backend as an accidental extra dependency.

from matplotlib.axes import Axes  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402


def draw_radar(axes: Axes, values: list[tuple[str, float]], *, title: str = "") -> None:
    """Draw a Spinnennetz/radar chart of already-normalized percentages (0-100, more with bonus tasks) into `axes`.

    `axes` must already have been created with `projection="polar"` (a
    plain rectangular Axes cannot be converted after the fact) - see
    `render_radar_chart` for the standalone-figure case and
    `student_result_report_renderer.py` for the full-report case, which
    both create their own `axes` and call this to actually draw into it.
    Purely a rendering step (Meilenstein 6 der Korrektor-Wunschliste,
    "Infrastructure rendert fertige Werte, berechnet nichts fachlich
    selbst") - `values` must already come from
    `korrektor.core.domain.student_result.task_competency_percentages`/
    `category_competency_percentages`.
    """
    labels = [label for label, _percent in values]
    percents = [percent for _label, percent in values]
    count = len(labels)
    if count == 0:
        axes.text(0.5, 0.5, "Keine Daten", ha="center", va="center", transform=axes.transAxes)
        return

    angles = [index / count * 2 * math.pi for index in range(count)]
    angles_closed = angles + angles[:1]
    percents_closed = percents + percents[:1]

    axes.plot(angles_closed, percents_closed, linewidth=2, color="#1d4ed8")
    axes.fill(angles_closed, percents_closed, alpha=0.25, color="#1d4ed8")
    axes.set_xticks(angles)
    axes.set_xticklabels(labels)
    top = percent_axis_top(percents)
    axes.set_ylim(0, top)
    axes.set_yticks([tick for tick in range(0, int(top) + 1, 25)])
    if title:
        axes.set_title(title)


def percent_axis_top(percents: list[float]) -> float:
    """Upper limit of a percent axis: 100, or the next multiple of 25 above a larger value.

    Bonus tasks allow more than 100 % (`student_result._summarize`); a fixed limit of
    100 would cut those values off.
    """
    largest = max(percents, default=0.0)
    return 100.0 if largest <= 100 else math.ceil(largest / 25.0) * 25.0


def draw_bar(axes: Axes, values: list[tuple[str, float]], *, title: str = "") -> None:
    """Draw a bar chart of already-normalized percentages (0-100, more with bonus tasks) into `axes`. See `draw_radar`."""
    labels = [label for label, _percent in values]
    percents = [percent for _label, percent in values]
    if not labels:
        axes.text(0.5, 0.5, "Keine Daten", ha="center", va="center", transform=axes.transAxes)
        return

    axes.bar(labels, percents, color="#1d4ed8")
    axes.set_ylim(0, percent_axis_top(percents))
    axes.set_ylabel("%")
    if title:
        axes.set_title(title)
    for label in axes.get_xticklabels():
        label.set_rotation(30)
        label.set_ha("right")


def render_count_bar_chart(values: list[tuple[str, int]], *, title: str = "", xlabel: str = "", ylabel: str = "Anzahl") -> Figure:
    """Bar chart of counts (e.g. how many persons reached which points) - integer y axis, not percent.

    Counterpart of ``render_bar_chart`` for frequencies; the counts come finished from the
    domain (``exam_evaluation.points_histogram``).
    """
    fig = Figure(figsize=(6.0, 3.2))
    axes = fig.add_subplot(111)
    if not values:
        axes.text(0.5, 0.5, "Keine Daten", ha="center", va="center", transform=axes.transAxes)
    else:
        axes.bar([label for label, _count in values], [count for _label, count in values], color="#1d4ed8")
        axes.yaxis.get_major_locator().set_params(integer=True)
        axes.set_ylabel(ylabel)
        if xlabel:
            axes.set_xlabel(xlabel)
    if title:
        axes.set_title(title)
    fig.tight_layout()
    return fig


def render_radar_chart(values: list[tuple[str, float]], *, title: str = "") -> Figure:
    """Render a standalone Spinnennetz/radar chart Figure. Uses the `Figure` API directly (not `pyplot`).

    so repeated calls in this long-running GUI process never leak into
    pyplot's global figure registry.
    """
    fig = Figure(figsize=(5.0, 5.0))
    axes = fig.add_subplot(111, polar=True)
    draw_radar(axes, values, title=title)
    fig.tight_layout()
    return fig


def render_bar_chart(values: list[tuple[str, float]], *, title: str = "") -> Figure:
    """Render a standalone bar chart Figure. See `render_radar_chart`."""
    fig = Figure(figsize=(6.0, 4.0))
    axes = fig.add_subplot(111)
    draw_bar(axes, values, title=title)
    fig.tight_layout()
    return fig


def figure_to_png_bytes(fig: Figure) -> bytes:
    """Render `fig` to PNG bytes, for display as a `tk.PhotoImage` (no file written)."""
    import io

    buffer = io.BytesIO()
    fig.savefig(buffer, format="png", dpi=100)
    return buffer.getvalue()


def figure_to_pdf_bytes(fig: Figure) -> bytes:
    """Render `fig` to single-page PDF bytes (no file written).

    Used to produce an insertable Statistikseite for
    `korrektor.infrastructure.pdf.pdf_document_writer.append_marked_stats_page`
    without writing an intermediate file to disk.
    """
    import io

    buffer = io.BytesIO()
    fig.savefig(buffer, format="pdf")
    return buffer.getvalue()


def save_figure(fig: Figure, path: Path) -> None:
    """Save `fig` atomically to `path`; the format comes from the file extension (.png/.jpg/.pdf).

    Rendered into memory first, then written in one step
    (`atomic_write_bytes`) - an existing export is never left half-written.
    A path without extension falls back to PNG (matplotlib's default).

    Raises:
        FileServiceError: the target could not be written (locked, write-protected ...).
    """
    import io

    buffer = io.BytesIO()
    fig.savefig(buffer, format=path.suffix.lstrip(".").lower() or "png")
    atomic_write_bytes(path, buffer.getvalue())
