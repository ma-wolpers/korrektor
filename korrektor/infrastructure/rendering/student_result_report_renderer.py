from __future__ import annotations

from typing import TYPE_CHECKING

from korrektor.core.domain.report_sections import (
    ABSENT_TEXT,
    ALL_REPORT_SECTIONS,
    SECTION_CATEGORIES,
    SECTION_CHART,
    SECTION_COURSE_GRADE,
    SECTION_SUMMARY,
    SECTION_TASKS,
    absence_note,
)
from korrektor.core.domain.student_result import (
    StudentResult,
    category_competency_percentages,
    task_competency_percentages,
)
from korrektor.infrastructure.rendering.competency_chart_renderer import draw_bar, draw_radar
from korrektor.infrastructure.rendering.matplotlib_loader import matplotlib_kit

if TYPE_CHECKING:  # matplotlib loads at the first report (matplotlib_loader)
    from matplotlib.figure import Figure


def _headline_parts(result: StudentResult, sections: frozenset[str]) -> list[str]:
    """Texte der Kopfzeile: Gesamt/Note (Baustein ``summary``) und die eingelesene Note (``course_grade``).

    Beide teilen sich eine Zeile, weil sie zusammen gelesen werden
    ("Gesamt: 34 / 40 | Note: 2 (85%) | Trendnote: 2-"); ohne Inhalt entfällt die Zeile.

    Args:
        result: Auswertung der Person.
        sections: Gewählte Bausteine.
    """
    parts: list[str] = []
    if SECTION_SUMMARY in sections:
        total_text = f"Gesamt: {_format_points(result.total_achieved_points, result.total_max_points, is_absent=result.all_absent)}"
        if result.grade_label is not None:
            total_text += f"  |  Note: {result.grade_label} ({result.grade_percentage:g}%)"
        parts.append(total_text)
    if SECTION_COURSE_GRADE in sections and result.course_grade is not None:
        parts.append(f"{result.course_grade.label}: {result.course_grade.value}")
    return parts


def _format_points(achieved: float | None, max_points: float, is_bonus: bool = False, *, is_absent: bool = False) -> str:
    """"1 / 2", "- / 2" while unscored, "entfällt" if the page is missing; a bonus task gets " (Bonus)" (its maximum is not in the total)."""
    if is_absent:
        return ABSENT_TEXT
    text = f"- / {max_points:g}" if achieved is None else f"{achieved:g} / {max_points:g}"
    return text + (" (Bonus)" if is_bonus else "")


def render_student_result_report(
    result: StudentResult,
    *,
    chart_type: str = "Spinnennetz",
    chart_scope: str = "Pro Aufgabe",
    sections: frozenset[str] = ALL_REPORT_SECTIONS,
) -> Figure:
    """Compose one full-page Auswertungs-Report for `result`: summary, per-task/-category tables, and a chart.

    Meilenstein 7 der Korrektor-Wunschliste: the export must represent the
    *complete* `StudentResult`, not just the chart - `matplotlib.savefig()`
    (called by the export usecase on the `Figure` this returns) is only the
    technical output mechanism, the actual "what goes into the export" is
    decided entirely here. Reuses `draw_radar`/`draw_bar`
    (`competency_chart_renderer.py`) for the chart panel instead of
    duplicating that drawing logic - this function only owns the page
    layout (`Figure.add_axes` placement) and the text/table panels.

    `sections` (zentraler Exportmodus, Korrektor-Wunschliste) picks which
    blocks to include (keys and order: `core/domain/report_sections`) - default
    is all (`ALL_REPORT_SECTIONS`), identical to
    the original fixed layout when the person has no eingelesene Note.
    ``summary`` and ``course_grade`` share the headline (`_headline_parts`);
    ``course_grade`` adds nothing for a person without such a grade.
    Blocks are stacked top-to-bottom in a fixed order (headline,
    then the task/category row, then the chart) using only as much
    vertical space as the *included* blocks need - an omitted block frees
    its space for whatever comes after it, rather than leaving a blank
    gap. Task and category tables sit side-by-side only when both are
    included; either alone takes the full row width. `sections == frozenset()`
    is tolerated here (renders just the title) - whether that is a valid
    *state* for a caller to reach is enforced one layer up (the
    zentraler-Exportmodus controller/GUI), not by this renderer.
    """
    fig = matplotlib_kit().Figure(figsize=(8.27, 11.69))  # A4 portrait, in inches
    fig.suptitle(result.display_name, fontsize=16, fontweight="bold")

    headline = _headline_parts(result, sections)
    show_tasks = SECTION_TASKS in sections
    show_categories = SECTION_CATEGORIES in sections
    show_chart = SECTION_CHART in sections

    cursor = 0.95  # upper bound of the still-free vertical space, below the title

    if headline:
        height = 0.05
        summary_axes = fig.add_axes((0.06, cursor - height, 0.88, height))
        summary_axes.axis("off")
        summary_axes.text(0.0, 0.5, "  |  ".join(headline), fontsize=12, va="center")
        absence = absence_note(result.absent_codes, result.pages_missing) if SECTION_SUMMARY in sections else ""
        if absence:
            summary_axes.text(0.0, -0.05, absence, fontsize=9, va="center", wrap=True)
        cursor -= height + 0.05

    if show_tasks or show_categories:
        height = 0.30
        row_bottom = cursor - height
        task_axes = None
        category_axes = None
        if show_tasks and show_categories:
            task_axes = fig.add_axes((0.06, row_bottom, 0.40, height))
            category_axes = fig.add_axes((0.54, row_bottom, 0.40, height))
        elif show_tasks:
            task_axes = fig.add_axes((0.06, row_bottom, 0.88, height))
        else:
            category_axes = fig.add_axes((0.06, row_bottom, 0.88, height))

        if task_axes is not None:
            task_axes.axis("off")
            task_axes.set_title("Pro Aufgabe", fontsize=11, loc="left")
            if result.task_results:
                task_axes.table(
                    cellText=[
                        [task.task_code, task.category_name, _format_points(task.achieved_points, task.max_points, task.is_bonus, is_absent=task.is_absent)]
                        for task in result.task_results
                    ],
                    colLabels=["Aufgabe", "Kategorie", "Punkte"],
                    loc="upper left",
                    cellLoc="left",
                )
        if category_axes is not None:
            category_axes.axis("off")
            category_axes.set_title("Pro Kategorie", fontsize=11, loc="left")
            if result.category_results:
                category_axes.table(
                    cellText=[
                        [category.name, _format_points(category.achieved_points, category.max_points, is_absent=category.is_absent)]
                        for category in result.category_results
                    ],
                    colLabels=["Kategorie", "Punkte"],
                    loc="upper left",
                    cellLoc="left",
                )
            else:
                category_axes.text(0.0, 0.9, "Keine Kategorien", fontsize=9, va="top")

        cursor = row_bottom - 0.07

    if show_chart:
        height = max(0.1, min(cursor - 0.04, 0.42))
        chart_axes = fig.add_axes((0.18, cursor - height, 0.64, height), polar=(chart_type == "Spinnennetz"))
        values = (
            category_competency_percentages(result) if chart_scope == "Pro Kategorie" else task_competency_percentages(result)
        )
        if chart_type == "Spinnennetz":
            draw_radar(chart_axes, values, title="Kompetenzgrad")
        else:
            draw_bar(chart_axes, values, title="Kompetenzgrad")

    return fig
