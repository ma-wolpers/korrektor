"""Right click on the correction canvas (real Tk event): what gets selected, which rows there are, what they do."""

from __future__ import annotations

import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, correction  # noqa: F401  (fixture)

from bw_gui.runtime import overlay_state
from bw_gui.testing.keys import press_key
from korrektor.adapters.gui import main_window_correction_context_menu as context_menu
from korrektor.core.domain.live_text import LIVE_POINTS, LiveValue
from korrektor.core.domain.models import PdfAnnotation


def _mark(name: str, x: float, y: float, content: str = "✓", kind: str = "symbol", **fields) -> PdfAnnotation:
    values = {"task_code": "1A", "region_id": "sup", "font_size": 20.0} | fields
    return PdfAnnotation(name, "Anna.pdf", 1, kind, content, "#d62828", x, y, **values)


@pytest.fixture
def window(correction, monkeypatch):  # noqa: F811
    """Two symbols and a text, nothing selected; the menu does not watch the real focus."""
    monkeypatch.setattr("bw_gui.menu._menu_focus.MenuFocusWatch._schedule_check", lambda _self: None)
    _add_marks(correction, _mark("a", 100, 100), _mark("b", 200, 100), _mark("t", 200, 170, "Gut", "text"))
    correction._annotation_clipboard = ()
    correction._mark_selection.clear()
    correction._render_correction_annotations()
    yield correction
    press_key(correction.root, "Escape")


@pytest.fixture
def opened(window, monkeypatch):
    """The rows of every menu opened, by label without its key; the menu really opens."""
    menus: list[dict] = []

    def show(widget, items, at):
        items = list(items)
        menus.append({item.label.split("  ")[0].split("\t")[0].split(" (")[0]: item for item in items if item.type != "separator"})
        return real(widget, items, at)

    real = context_menu.show_context_menu
    monkeypatch.setattr(context_menu, "show_context_menu", show)
    return menus


def _at(window, name: str) -> tuple[float, float]:
    box = window._mark_layer.box(name)
    return box.cx, box.cy


def _right_click(window, place: tuple[float, float]) -> None:
    canvas = window._correction_canvas
    point = {"x": round(place[0] - canvas.canvasx(0)), "y": round(place[1] - canvas.canvasy(0))}
    canvas.event_generate("<ButtonPress-3>", **point)
    canvas.event_generate("<ButtonRelease-3>", **point)
    window.root.update()


def _marks(window) -> list[PdfAnnotation]:
    return window._current_exam.pdf_annotations


def test_a_symbol_is_selected_and_offers_the_commands_for_one_mark(window, opened):
    _right_click(window, _at(window, "a"))
    assert window._mark_selection.ids == ("a",) and overlay_state(window.root).menu_open
    assert list(opened[0]) == [
        "Kopieren", "Ausschneiden", "Duplizieren", "Einfügen", "Durchdrücken",
        "Horizontal spiegeln", "Vertikal spiegeln", "Löschen",
    ]  # fmt: skip
    assert opened[0]["Einfügen"].type == "disabled"


def test_escape_closes_the_menu_and_not_the_correction(window, opened):
    _right_click(window, _at(window, "a"))
    press_key(window.root, "Escape")
    window.root.update()
    assert not overlay_state(window.root).menu_open and window._correction_mode_active


def test_a_mark_of_a_selection_keeps_the_selection_another_one_replaces_it(window, opened):
    window._mark_selection.select("a", "b")
    _right_click(window, _at(window, "a"))
    assert window._mark_selection.ids == ("a", "b") and "Durchdrücken" not in opened[-1]
    opened[-1]["Löschen"].command()
    assert [mark.annotation_id for mark in _marks(window)] == ["t"]
    _right_click(window, _at(window, "t"))
    assert window._mark_selection.ids == ("t",)


def test_a_text_can_be_rewritten_but_not_mirrored(window, opened):
    _right_click(window, _at(window, "t"))
    assert "Text bearbeiten" in opened[0] and "Horizontal spiegeln" not in opened[0]
    press_key(window.root, "Escape")
    opened[0]["Text bearbeiten"].command()
    assert window._mark_text_editor.is_open and window._mark_text_editor.target == "t"


def test_an_inserted_value_cannot_be_rewritten(window):
    value = _mark("v", 1, 1, "3", "text", live_value=LiveValue(LIVE_POINTS, ("1A",)))
    assert all(item.label != "Text bearbeiten" for item in window._mark_menu_items([value], None))


def test_a_mark_pressed_through_offers_both_ways_out(window):
    labels = [item.label for item in window._mark_menu_items([_mark("s", 1, 1, sync_group_id="g")], None)]
    assert "Durchdrücken aufheben (Kopien entfernen)" in labels and "Nur diese Markierung entkoppeln" in labels
    assert "Durchdrücken" not in labels


def test_a_free_spot_clears_the_selection_and_pastes_into_the_region_that_was_clicked(window, opened):
    window._mark_selection.select("a")
    assert window._copy_selected_correction_annotation()
    second = window._correction_segments[1]
    _right_click(window, (20.0, second.y_offset + second.height - 8.0))
    assert window._mark_selection.ids == () and list(opened[0]) == ["Einfügen"]
    opened[0]["Einfügen"].command()
    assert _marks(window)[-1].region_id == second.region_id == "anna2"


def test_a_text_being_typed_is_finished_first(window, opened):
    window._set_correction_marker_tool("text")
    Mouse(window).click((140.0, 130.0))
    window._mark_text_editor.field.set("Neu")
    _right_click(window, _at(window, "a"))
    assert not window._mark_text_editor.is_open and _marks(window)[-1].content == "Neu"
    assert window._mark_selection.ids == ("a",)


def test_nothing_opens_while_a_mark_is_dragged(window, opened):
    mouse = Mouse(window)
    mouse.press(_at(window, "a"))
    _right_click(window, _at(window, "b"))
    assert opened == [] and window._mark_gesture is not None
    mouse.release(_at(window, "a"))
