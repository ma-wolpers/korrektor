"""Text on the page: writing, changing, discarding - and nothing gets lost when the view changes."""

from __future__ import annotations

from tkinter import font as tkfont

import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)
from tk_test_support import settle

from korrektor.core.domain.live_text import LIVE_POINTS, LiveValue
from korrektor.core.domain.mark_geometry import EM_PER_FONT_SIZE
from korrektor.core.domain.mark_tools import SELECT_TOOL, text_tool
from korrektor.core.domain.models import PdfAnnotation
from korrektor.infrastructure.rendering.mark_renderer import EXPORT_PX_PER_PT, MarkStyle, text_line_start
from bw_gui.testing.keys import press_key

PLACE = (140.0, 130.0)


def _text(name: str = "t", content: str = "Gut", **fields) -> PdfAnnotation:
    values = {"task_code": "1A", "region_id": "sup", "font_size": 20.0} | fields
    return PdfAnnotation(name, "Anna.pdf", 1, "text", content, "#d62828", 200, 170, **values)


def _write(window, text: str) -> None:
    """Type into the open field (replaces what is there)."""
    window._mark_text_editor.field.set(text)


def _marks(window) -> list[PdfAnnotation]:
    return window._current_exam.pdf_annotations


def _centre(window, name: str) -> tuple[float, float]:
    box = window._mark_layer.box(name)
    return box.cx, box.cy


def _line_start(window, mark: PdfAnnotation) -> tuple[float, float]:
    """Where the first line of the shown text begins on the canvas."""
    scale = window._segment_for_annotation(mark).scale
    return window._mark_layer.box(mark.annotation_id).to_page(*text_line_start(MarkStyle.of(mark), scale))


@pytest.fixture
def writing(correction):
    """The correction with the text tool chosen."""
    correction._set_correction_marker_tool("text")
    return correction


def test_a_click_with_the_text_tool_opens_a_field_and_the_text_stays_where_it_was_typed(writing):
    window, mouse = writing, Mouse(writing)
    mouse.click(PLACE)
    assert window._mark_text_editor.is_open and _marks(window) == []
    _write(window, "Schau dir\ndie Einheit an")
    window._mark_text_editor.commit()

    (mark,) = _marks(window)
    assert (mark.annotation_type, mark.content, mark.region_id, mark.task_code) == ("text", "Schau dir\ndie Einheit an", "sup", "1A")
    assert _saved_mark(window, mark.annotation_id).content == mark.content
    x, y = _line_start(window, mark)
    em = mark.font_size * EM_PER_FONT_SIZE * window._correction_segments[0].scale
    assert (x, y) == pytest.approx((PLACE[0], PLACE[1] - 0.66 * em), abs=1.0)
    assert window._mark_selection.single == mark.annotation_id


@pytest.mark.parametrize("key", ["times", "ink_free"])
def test_a_text_is_typed_in_the_font_it_is_drawn_in_and_stays_in_place(correction, key):
    window = correction
    _add_marks(window, _text(content="Rechenweg", text_font=key))
    before = _line_start(window, _marks(window)[0])
    Mouse(window).double_click(_centre(window, "t"))
    shown = tkfont.Font(root=window.tk_root, font=window._mark_text_editor.field.text["font"]).actual()
    assert (shown["family"], shown["weight"]) == {"times": ("Times New Roman", "bold"), "ink_free": ("Ink Free", "normal")}[key]
    _write(window, "Rechenweg fehlt")
    window._mark_text_editor.commit()
    assert _saved_mark(window, "t").text_font == key
    assert _line_start(window, _marks(window)[0]) == pytest.approx(before, abs=1.0)


def test_a_click_beside_an_open_text_finishes_it_and_sets_nothing_new(writing):
    window, mouse = writing, Mouse(writing)
    mouse.click(PLACE)
    _write(window, "Gut")
    mouse.click((400.0, 300.0))
    assert [mark.content for mark in _marks(window)] == ["Gut"] and not window._mark_text_editor.is_open
    mouse.click((400.0, 300.0))
    assert window._mark_text_editor.is_open


def test_nothing_typed_sets_nothing_and_makes_no_undo_step(writing):
    window = writing
    steps = len(window.deps.undo_history._undo_stack)
    Mouse(window).click(PLACE)
    window._mark_text_editor.commit()
    assert _marks(window) == [] and len(window.deps.undo_history._undo_stack) == steps


@pytest.mark.parametrize("angle", [0.0, 90.0, 30.0])
def test_a_double_click_changes_a_text_in_place(correction, angle):
    window, mouse = correction, Mouse(correction)
    _add_marks(window, _text(rotation_deg=angle))
    before = _line_start(window, window._annotation_by_id("t"))
    steps = len(window.deps.undo_history._undo_stack)

    mouse.double_click(_centre(window, "t"))
    assert window._mark_text_editor.field.get() == "Gut" and "t" not in window._mark_layer
    assert not any(window._tool_bar_model.is_enabled(command.item.key) for command in window._selection_commands_on_bar)
    _write(window, "Gut erklärt, aber zu kurz")
    window._mark_text_editor.commit()

    saved = _saved_mark(window, "t")
    assert (saved.content, saved.rotation_deg) == ("Gut erklärt, aber zu kurz", angle)
    assert _line_start(window, window._annotation_by_id("t")) == pytest.approx(before, abs=1.5)
    assert len(window.deps.undo_history._undo_stack) == steps + 1
    assert window._controller.undo() and _saved_mark(window, "t").content == "Gut"


def test_escape_keeps_the_old_text_and_the_mark_is_back(correction):
    window = correction
    _add_marks(window, _text())
    Mouse(window).double_click(_centre(window, "t"))
    _write(window, "weg damit")
    assert press_key(window._mark_text_editor.field.text, "Escape")
    assert not window._mark_text_editor.is_open and window._correction_mode_active
    assert window._annotation_by_id("t").content == "Gut" and "t" in window._mark_layer


def test_an_unchanged_text_saves_nothing_and_an_emptied_one_is_deleted(correction):
    window, mouse = correction, Mouse(correction)
    _add_marks(window, _text())
    steps = len(window.deps.undo_history._undo_stack)
    mouse.double_click(_centre(window, "t"))
    window._mark_text_editor.commit()
    assert len(window.deps.undo_history._undo_stack) == steps
    mouse.double_click(_centre(window, "t"))
    _write(window, "")
    window._mark_text_editor.commit()
    assert _marks(window) == []


def test_a_double_click_on_a_symbol_opens_nothing(correction):
    window = correction
    _add_marks(window, PdfAnnotation("s", "Anna.pdf", 1, "symbol", "✓", "#d62828", 200, 170, task_code="1A", region_id="sup"))
    Mouse(window).double_click(_centre(window, "s"))
    assert not window._mark_text_editor.is_open and len(_marks(window)) == 1


def test_an_inserted_value_cannot_be_rewritten(correction):
    window = correction
    _add_marks(window, _text(live_value=LiveValue(LIVE_POINTS, ("1A",))))
    Mouse(window).double_click(_centre(window, "t"))
    assert not window._mark_text_editor.is_open and "folgen den Punkten" in window._status_var.get()


def test_copies_with_the_same_text_change_and_others_keep_theirs(correction):
    window = correction
    same = _text("same", sync_group_id="g")
    same.student_pdf = "Ben.pdf"
    other = _text("other", "Anders", sync_group_id="g")
    other.student_pdf = "Ben.pdf"
    _add_marks(window, _text(sync_group_id="g"), same, other)
    Mouse(window).double_click(_centre(window, "t"))
    _write(window, "Sehr gut")
    window._mark_text_editor.commit()
    mine, copy = _saved_mark(window, "t"), _saved_mark(window, "same")
    assert (copy.content, copy.x, copy.y) == (mine.content, mine.x, mine.y) == ("Sehr gut", mine.x, mine.y)
    assert _saved_mark(window, "other").content == "Anders"


@pytest.mark.parametrize(
    "leave",
    [
        lambda window: window._change_correction_zoom(25),
        lambda window: window._change_correction_student(1),
        lambda window: window._cycle_correction_task(1),
        lambda window: window._switch_correction_step("results"),
        lambda window: window._write_pdfs_now(),
        lambda window: window._stop_correction_mode(silent=True),
        lambda window: window._flush_pending_pdfs(),
    ],
    ids=["zoom", "person", "task", "step", "pdf", "stop", "close"],
)
def test_a_text_being_typed_survives_every_way_out(writing, leave):
    window = writing
    Mouse(window).click(PLACE)
    _write(window, "Fast fertig")
    leave(window)
    settle(window)
    repository = window.deps.exam_repository
    (mark,) = repository.load_exam(repository.exam_file_for_id("exam-segments")).pdf_annotations
    assert (mark.content, mark.student_pdf, mark.task_code) == ("Fast fertig", "Anna.pdf", "1A")
    assert not window._mark_text_editor.is_open
    assert not [item for item in window._correction_canvas.find_all() if window._correction_canvas.type(item) == "window"]


def test_the_undo_menu_takes_back_the_text_just_typed(writing):
    window = writing
    Mouse(window).click(PLACE)
    _write(window, "Doch nicht")
    window._menu_undo()
    assert _marks(window) == [] and not window._mark_text_editor.is_open


@pytest.mark.parametrize(
    ("text", "literal"), [(r"Ableitung $f'(x)=\frac{1}{2}$", False), ("kostet 5$", True), (r"$\frac{1}{$ und $x$", True)]
)
def test_a_broken_formula_is_set_as_typed_and_named_in_the_status_line(writing, text, literal):
    window = writing
    Mouse(window).click(PLACE)
    _write(window, text)
    window._mark_text_editor.commit()
    assert _marks(window)[-1].content == text
    assert ("wörtlich" in window._status_var.get()) is literal


def test_entf_and_arrows_belong_to_the_field_while_typing(correction):
    window = correction
    _add_marks(window, _text())
    window._mark_selection.select("t")
    window._render_correction_annotations()
    window._correction_comment_entry.focus_force()
    window.update()
    if window.root.focus_get() is not window._correction_comment_entry:
        pytest.skip("Fenster bekommt keinen Fokus")
    window._on_delete_region_key(None)
    assert window._annotation_by_id("t") is not None
    window._on_right_key(None)
    assert window._current_correction_student().student_id == "anna"
    Mouse(window).double_click(_centre(window, "t"))
    window.update()
    window._on_delete_region_key(None)
    window._on_right_key(None)
    assert window._annotation_by_id("t") is not None and window._current_correction_student().student_id == "anna"


def test_a_ready_text_stands_where_the_same_words_would_have_been_typed(writing):
    window, mouse = writing, Mouse(writing)
    mouse.click(PLACE)
    _write(window, "Einheit fehlt\nm/s")
    window._mark_text_editor.commit()
    window._choose_tool(text_tool("Einheit fehlt\nm/s"))
    window._mark_selection.clear()
    window._use_tool_at(window._correction_tool, *PLACE)
    typed, ready = _marks(window)
    assert not window._mark_text_editor.is_open
    assert (ready.content, ready.x, ready.y, ready.text_paper) == (typed.content, typed.x, typed.y, typed.text_paper)


def test_the_select_tool_sets_nothing_and_takes_the_selection_away(writing):
    window = writing
    _add_marks(window, _text())
    window._choose_tool(SELECT_TOOL)
    window._mark_selection.select("t")
    Mouse(window).click((20.0, 20.0))
    assert [mark.annotation_id for mark in _marks(window)] == ["t"]
    assert window._mark_selection.ids == ()


def test_the_text_tool_has_its_key_and_the_supersymbol_refuses_it(writing, monkeypatch):
    from korrektor.adapters.gui import dialog_services

    window, shown = writing, []
    monkeypatch.setattr(dialog_services.messagebox, "showinfo", lambda title, text, **_: shown.append(text))
    window._set_correction_marker_tool("check")
    assert str(window._correction_canvas.cget("cursor")) == ""
    assert press_key(window._correction_canvas, "k", char="k")
    assert window._correction_tool.key == "text" and str(window._correction_canvas.cget("cursor")) == "xterm"
    window._start_supersymbol_filter()
    assert "Supersymbol" in shown[-1] and not window._supersymbol_filter_active


def test_the_line_start_is_where_tk_begins_the_line():
    """The drawn "x" is lower than "T", but both lines begin at the same height."""
    small, tall = (MarkStyle("text", text, "#d62828", 20.0) for text in ("xx", "TT"))
    em = 20.0 * EM_PER_FONT_SIZE * EXPORT_PX_PER_PT
    from korrektor.infrastructure.rendering.mark_renderer import render_mark

    def ink_top_below_line(style) -> float:
        """Distance from the top of the line to the ink, in em."""
        height = render_mark(style, EXPORT_PX_PER_PT).unturned_px[1]
        return (-height / 2 - text_line_start(style, EXPORT_PX_PER_PT)[1]) / em + 0.08

    assert ink_top_below_line(small) - ink_top_below_line(tall) == pytest.approx(0.2, abs=0.06)
