from __future__ import annotations

from typing import TYPE_CHECKING

from korrektor.core.domain.report_sections import (
    ABSENT_TEXT,
    ALL_REPORT_SECTIONS,
    SECTION_CATEGORIES,
    SECTION_CHART,
    SECTION_CLASS_NOTES,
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
from korrektor.infrastructure.rendering.class_notes_layout import FONT_FAMILY, FONT_PT, LINE_PT, TITLE_PT, class_note_lines
from korrektor.infrastructure.rendering.competency_chart_renderer import draw_bar, draw_radar
from korrektor.infrastructure.rendering.matplotlib_loader import matplotlib_kit

if TYPE_CHECKING:  # matplotlib loads at the first report (matplotlib_loader)
    from matplotlib.figure import Figure


_PAGE_INCHES = (8.27, 11.69)  # A4 portrait
_LEFT, _WIDTH = 0.06, 0.88
_NOTES_WIDTH = 0.85
"""A little less than the blocks: a PNG or JPG rounds letter widths to pixels, its lines get up to 3 % longer."""
_TOP = 0.95
"""Upper end of the blocks, below the title (all heights are shares of the page)."""
_BOTTOM = 0.04
_HEADLINE_HEIGHT = 0.05
_TABLES_HEIGHT = 0.30
_TABLE_ROW_PT = 12.0
"""Height matplotlib gives a table row at its font size of 10 (checked by a test)."""
_GAP = 0.07
"""Below a block, where the next one has its title."""
_GAP_BEFORE_NOTES = 0.03
"""Less than `_GAP`: the notes have their title inside their own block."""
_MIN_CHART_HEIGHT = 0.20
"""The notes for the class may make the chart this small, not smaller."""


def _pt(points: float) -> float:
    """Points as a share of the page's height."""
    return points / 72.0 / _PAGE_INCHES[1]


def _tables_top(result: StudentResult, sections: frozenset[str]) -> float:
    """Upper edge of the tables: below the headline, if there is one."""
    return _TOP - (_HEADLINE_HEIGHT + 0.05 if _headline_parts(result, sections) else 0.0)


def _below_tables(result: StudentResult, sections: frozenset[str]) -> float:
    """Where the free part of the page begins below headline and tables.

    Notes follow directly below the last row, so that a short table leaves them its room. Without
    notes the chart keeps its usual place, unless there are so many tasks that the table is longer.
    """
    top = _tables_top(result, sections)
    rows = max(
        len(result.task_results) + 1 if SECTION_TASKS in sections else 0,
        len(result.category_results) + 1 if SECTION_CATEGORIES in sections else 0,
    )
    if rows == 0:
        return top
    drawn = _pt(rows * _TABLE_ROW_PT)
    return top - (drawn + _GAP_BEFORE_NOTES if _note_lines(result, sections) else max(drawn, _TABLES_HEIGHT) + _GAP)


def _note_lines(result: StudentResult, sections: frozenset[str]) -> tuple[str, ...]:
    """The notes for the class as printed lines; none if the section is not chosen."""
    return class_note_lines(result.class_notes, _NOTES_WIDTH * _PAGE_INCHES[0] * 72.0) if SECTION_CLASS_NOTES in sections else ()


def class_note_lines_too_many(result: StudentResult, sections: frozenset[str] = ALL_REPORT_SECTIONS) -> int:
    """How many lines of the notes for the class have no room on this person's page; 0 = everything fits."""
    lines = _note_lines(result, sections)
    if not lines:
        return 0
    reserved = _BOTTOM + (_MIN_CHART_HEIGHT + _GAP if SECTION_CHART in sections else 0.0)
    room = _below_tables(result, sections) - reserved - _pt(TITLE_PT)
    return max(0, len(lines) - int(room / _pt(LINE_PT)))


def _draw_class_notes(fig: Figure, lines: tuple[str, ...], top: float) -> float:
    """Draw the notes below ``top``; returns where the next block may begin."""
    fig.text(_LEFT, top, "Zu den Aufgaben", fontsize=11, va="top")
    first = top - _pt(TITLE_PT)
    for number, line in enumerate(lines):
        fig.text(_LEFT, first - number * _pt(LINE_PT), line, fontsize=FONT_PT, family=FONT_FAMILY, va="top", parse_math=False)
    return first - len(lines) * _pt(LINE_PT) - _GAP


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
    ``class_notes`` stand below the tables; the chart gets smaller for them.
    If they do not fit even so, this raises a ``ValueError``; callers ask
    `class_note_lines_too_many` first, nothing is ever cut off.
    Blocks are stacked top-to-bottom in a fixed order (headline,
    then the task/category row, the notes, then the chart) using only as much
    vertical space as the *included* blocks need - an omitted block frees
    its space for whatever comes after it, rather than leaving a blank
    gap. Task and category tables sit side-by-side only when both are
    included; either alone takes the full row width. `sections == frozenset()`
    is tolerated here (renders just the title) - whether that is a valid
    *state* for a caller to reach is enforced one layer up (the
    zentraler-Exportmodus controller/GUI), not by this renderer.
    """
    if class_note_lines_too_many(result, sections):
        raise ValueError("Die Notizen für die Klasse passen nicht auf die Feedbackseite.")
    fig = matplotlib_kit().Figure(figsize=_PAGE_INCHES)
    fig.suptitle(result.display_name, fontsize=16, fontweight="bold")

    headline = _headline_parts(result, sections)
    show_tasks = SECTION_TASKS in sections
    show_categories = SECTION_CATEGORIES in sections
    show_chart = SECTION_CHART in sections

    if headline:
        summary_axes = fig.add_axes((_LEFT, _TOP - _HEADLINE_HEIGHT, _WIDTH, _HEADLINE_HEIGHT))
        summary_axes.axis("off")
        summary_axes.text(0.0, 0.5, "  |  ".join(headline), fontsize=12, va="center")
        absence = absence_note(result.absent_codes, result.pages_missing) if SECTION_SUMMARY in sections else ""
        if absence:
            summary_axes.text(0.0, -0.05, absence, fontsize=9, va="center", wrap=True)

    cursor = _below_tables(result, sections)  # upper bound of the still-free vertical space

    if show_tasks or show_categories:
        height = _TABLES_HEIGHT
        row_bottom = _tables_top(result, sections) - height
        task_axes = None
        category_axes = None
        if show_tasks and show_categories:
            task_axes = fig.add_axes((_LEFT, row_bottom, 0.40, height))
            category_axes = fig.add_axes((0.54, row_bottom, 0.40, height))
        elif show_tasks:
            task_axes = fig.add_axes((_LEFT, row_bottom, _WIDTH, height))
        else:
            category_axes = fig.add_axes((_LEFT, row_bottom, _WIDTH, height))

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

    if notes := _note_lines(result, sections):
        cursor = _draw_class_notes(fig, notes, cursor)

    if show_chart:
        height = max(0.1, min(cursor - _BOTTOM, 0.42))
        chart_axes = fig.add_axes((0.18, cursor - height, 0.64, height), polar=(chart_type == "Spinnennetz"))
        values = (
            category_competency_percentages(result) if chart_scope == "Pro Kategorie" else task_competency_percentages(result)
        )
        if chart_type == "Spinnennetz":
            draw_radar(chart_axes, values, title="Kompetenzgrad")
        else:
            draw_bar(chart_axes, values, title="Kompetenzgrad")

    return fig
