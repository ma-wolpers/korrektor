from dataclasses import replace
from pathlib import Path

import pytest

from korrektor.core.domain.course_grades import CourseGradeEntry
from korrektor.core.domain.grading_scale import SCALE_TYPE_SCHOOL_1_6, GradeThreshold, GradingScaleSnapshot
from korrektor.core.domain.models import TaskCategory, TaskDefinition
from korrektor.core.domain.report_sections import ALL_REPORT_SECTIONS, REPORT_SECTIONS, SECTION_CLASS_NOTES, SECTION_COURSE_GRADE
from korrektor.core.domain.student_absence import NOTHING_ABSENT
from korrektor.core.domain.student_result import compute_student_result
from korrektor.infrastructure.rendering.class_notes_layout import class_note_lines
from korrektor.infrastructure.rendering.competency_chart_renderer import save_figure
from korrektor.infrastructure.rendering.student_result_report_renderer import class_note_lines_too_many, render_student_result_report


def _result():
    snapshot = GradingScaleSnapshot(
        source_scale_id="scale-1",
        name="Mathe 8",
        subject="Mathe",
        year="8",
        school="Musterschule",
        scale_type=SCALE_TYPE_SCHOOL_1_6,
        thresholds=[GradeThreshold(min_percent=80.0, grade_label="1"), GradeThreshold(min_percent=50.0, grade_label="2")],
        assigned_at="2026-09-20T10:00:00.000000Z",
    )
    return compute_student_result(
        student_id="alice",
        display_name="Alice",
        scores_by_task={"1A": 5.0, "1B": 4.0, "2A": 9.0},
        all_tasks=[
            TaskDefinition(code="1A", name="1A", max_points=5.0),
            TaskDefinition(code="1B", name="1B", max_points=5.0),
            TaskDefinition(code="2A", name="2A", max_points=10.0),
        ],
        categories=[TaskCategory(category_id="cat-geo", name="Geometrie"), TaskCategory(category_id="cat-alg", name="Algebra")],
        category_assignments={"1A": "cat-geo", "1B": "cat-geo", "2A": "cat-alg"},
        grading_scale_snapshot=snapshot,
        course_grade=None,
        class_notes={},
        absence=NOTHING_ABSENT,
    )


def test_render_student_result_report_radar_saves_as_png(tmp_path: Path) -> None:
    fig = render_student_result_report(_result(), chart_type="Spinnennetz", chart_scope="Pro Aufgabe")
    out_path = tmp_path / "alice.png"

    save_figure(fig, out_path)

    assert out_path.exists()
    assert out_path.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_render_student_result_report_bar_saves_as_pdf(tmp_path: Path) -> None:
    fig = render_student_result_report(_result(), chart_type="Balken", chart_scope="Pro Kategorie")
    out_path = tmp_path / "alice.pdf"

    save_figure(fig, out_path)

    assert out_path.exists()
    assert out_path.read_bytes().startswith(b"%PDF")


def test_render_student_result_report_saves_as_jpg(tmp_path: Path) -> None:
    fig = render_student_result_report(_result())
    out_path = tmp_path / "alice.jpg"

    save_figure(fig, out_path)

    assert out_path.exists()
    assert out_path.read_bytes().startswith(b"\xff\xd8\xff")


def test_render_student_result_report_task_table_shows_category_column() -> None:
    """Each task row must show which category it belongs to, not just its code/points."""
    fig = render_student_result_report(_result())

    task_axes = fig.axes[1]  # summary, task table, category table, chart - in that add_axes order
    table = task_axes.tables[0]
    header_texts = [table[0, col].get_text().get_text() for col in range(3)]
    assert header_texts == ["Aufgabe", "Kategorie", "Punkte"]

    rows_by_task = {
        table[row, 0].get_text().get_text(): table[row, 1].get_text().get_text() for row in range(1, 4)
    }
    assert rows_by_task["1A"] == "Geometrie"
    assert rows_by_task["1B"] == "Geometrie"
    assert rows_by_task["2A"] == "Algebra"


def test_render_student_result_report_handles_no_categories_no_grade() -> None:
    result = compute_student_result(
        student_id="bob",
        display_name="Bob",
        scores_by_task={"1A": 3.0},
        all_tasks=[TaskDefinition(code="1A", name="1A", max_points=5.0)],
        categories=[],
        category_assignments={},
        grading_scale_snapshot=None,
        course_grade=None,
        class_notes={},
        absence=NOTHING_ABSENT,
    )

    fig = render_student_result_report(result)

    assert fig is not None


def test_render_student_result_report_empty_sections_renders_only_title() -> None:
    """Zentraler Exportmodus: `sections == frozenset()` must not crash the renderer itself -
    that invalid *state* is rejected one layer up (Batch-Export-Controller/GUI), not here."""
    fig = render_student_result_report(_result(), sections=frozenset())

    assert fig.axes == []
    assert fig._suptitle.get_text() == "Alice"


def test_render_student_result_report_summary_only_has_one_axes() -> None:
    fig = render_student_result_report(_result(), sections=frozenset({"summary"}))

    assert len(fig.axes) == 1
    (summary_axes,) = fig.axes
    assert "Gesamt:" in summary_axes.texts[0].get_text()


def test_render_student_result_report_chart_only_has_one_axes() -> None:
    fig = render_student_result_report(_result(), sections=frozenset({"chart"}))

    assert len(fig.axes) == 1


def test_render_student_result_report_tasks_only_omits_category_table() -> None:
    fig = render_student_result_report(_result(), sections=frozenset({"tasks"}))

    assert len(fig.axes) == 1
    (task_axes,) = fig.axes
    assert task_axes.get_title(loc="left") == "Pro Aufgabe"


def test_render_student_result_report_categories_only_omits_task_table() -> None:
    fig = render_student_result_report(_result(), sections=frozenset({"categories"}))

    assert len(fig.axes) == 1
    (category_axes,) = fig.axes
    assert category_axes.get_title(loc="left") == "Pro Kategorie"


def test_render_student_result_report_tasks_and_categories_side_by_side() -> None:
    fig = render_student_result_report(_result(), sections=frozenset({"tasks", "categories"}))

    assert len(fig.axes) == 2
    task_axes, category_axes = fig.axes
    assert task_axes.get_position().x0 < category_axes.get_position().x0


def test_render_student_result_report_all_sections_constant_matches_default() -> None:
    fig_default = render_student_result_report(_result())
    fig_explicit = render_student_result_report(_result(), sections=ALL_REPORT_SECTIONS)

    assert len(fig_default.axes) == len(fig_explicit.axes) == 4


def test_report_marks_bonus_tasks_in_the_points_column() -> None:
    result = compute_student_result(
        student_id="alice",
        display_name="Alice",
        scores_by_task={"1A": 5.0, "2C": 1.0},
        all_tasks=[TaskDefinition("1A", "1A", 5.0), TaskDefinition("2C", "2C", 2.0, is_bonus=True)],
        categories=[],
        category_assignments={},
        grading_scale_snapshot=None,
        course_grade=None,
        class_notes={},
        absence=NOTHING_ABSENT,
    )
    table = render_student_result_report(result).axes[1].tables[0]
    points = {table[row, 0].get_text().get_text(): table[row, 2].get_text().get_text() for row in range(1, 3)}
    assert points == {"1A": "5 / 5", "2C": "1 / 2 (Bonus)"}


def _headline_text(fig) -> str:
    """Text of the first (headline) axes."""
    return fig.axes[0].texts[0].get_text()


def test_course_grade_joins_the_headline() -> None:
    result = replace(_result(), course_grade=CourseGradeEntry("Trendnote", "2-"))
    assert _headline_text(render_student_result_report(result)).endswith("  |  Trendnote: 2-")
    without = render_student_result_report(result, sections=ALL_REPORT_SECTIONS - {SECTION_COURSE_GRADE})
    assert "Trendnote" not in _headline_text(without)


def test_course_grade_alone_still_gets_a_headline() -> None:
    result = replace(_result(), course_grade=CourseGradeEntry("Endnote", "1"))
    fig = render_student_result_report(result, sections=frozenset({"course_grade"}))
    assert len(fig.axes) == 1 and _headline_text(fig) == "Endnote: 1"
    assert render_student_result_report(_result(), sections=frozenset({"course_grade"})).axes == []


def test_report_sections_are_one_ordered_source():
    keys = [section.key for section in REPORT_SECTIONS]
    assert keys == ["summary", "course_grade", "tasks", "categories", "class_notes", "chart"]
    assert len(set(keys)) == len(keys) and ALL_REPORT_SECTIONS == frozenset(keys)
    assert all(section.label for section in REPORT_SECTIONS)


def _free_texts(fig) -> list[str]:
    """What stands directly on the page: name, title of the notes and their lines."""
    return [text.get_text() for text in fig.texts]


def test_notes_for_the_class_stand_between_tables_and_chart_word_for_word() -> None:
    note = "Kostet 5 $ und 3 $: Einheiten üben. " + "Rechenweg aufschreiben " * 12
    result = replace(_result(), class_notes=(("1A", note + "\nZweite Zeile"), ("2A", "Gut gemacht")))
    fig = render_student_result_report(result)
    title, *lines = _free_texts(fig)[1:]
    assert " ".join(lines).split() == f"1A: {note} Zweite Zeile 2A: Gut gemacht".split() and title == "Zu den Aufgaben"
    assert "Zweite Zeile" in lines and lines[-1] == "2A: Gut gemacht"
    fig.canvas.draw()
    page = fig.bbox
    boxes = [text.get_window_extent() for text in fig.texts[1:]]
    assert all(page.x0 <= box.x0 and box.x1 <= page.x1 * 0.945 for box in boxes)  # inside the margins
    chart, tables = fig.axes[-1].get_tightbbox(), [axes.tables[0].get_window_extent().y0 for axes in fig.axes[1:3]]
    assert max(box.y1 for box in boxes) < min(tables) and chart.y1 < min(box.y0 for box in boxes)
    long = render_student_result_report(replace(result, class_notes=(("1A", "\n".join(["Zeile"] * 20)),)))
    assert long.axes[-1].get_position().height < fig.axes[-1].get_position().height  # only what does not fit otherwise makes it smaller


def test_notes_that_do_not_fit_are_counted_and_never_cut_off() -> None:
    fits = replace(_result(), class_notes=(("1A", "\n".join(["Zeile"] * 20)),))
    assert class_note_lines_too_many(fits) == 0
    too_long = replace(_result(), class_notes=(("1A", "\n".join(["Zeile"] * 60)),))
    missing = class_note_lines_too_many(too_long)
    assert missing > 0
    assert class_note_lines_too_many(replace(too_long, class_notes=(("1A", "\n".join(["Zeile"] * (60 - missing))),))) == 0
    with pytest.raises(ValueError):
        render_student_result_report(too_long)
    without = ALL_REPORT_SECTIONS - {SECTION_CLASS_NOTES}
    assert class_note_lines_too_many(too_long, without) == 0 and "Zu den Aufgaben" not in _free_texts(render_student_result_report(too_long, sections=without))
    alone = frozenset({SECTION_CLASS_NOTES})
    assert class_note_lines_too_many(too_long, alone) < missing  # alone it has the whole page


def test_a_table_with_many_tasks_ends_above_notes_and_chart() -> None:
    many = [replace(_result().task_results[0], task_code=str(number)) for number in range(30)]
    for notes in ((), (("1", "Rechenweg üben"),)):
        fig = render_student_result_report(replace(_result(), task_results=many, class_notes=notes))
        fig.canvas.draw()
        table = fig.axes[1].tables[0].get_window_extent()
        below = [text.get_window_extent().y1 for text in fig.texts[1:]] or [fig.axes[-1].get_tightbbox().y1]
        assert table.y0 > max(below)


def test_a_word_longer_than_a_line_is_split_not_lost() -> None:
    word = "W" * 300
    lines = class_note_lines((("1A", word),), 400.0)
    assert len(lines) > 2 and "".join(lines) == f"1A:{word}"
