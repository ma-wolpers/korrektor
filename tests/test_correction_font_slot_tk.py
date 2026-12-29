"""The place "Schrift" on the tool bar: font and size for new marks and for the selected ones (real Tk, synthetic exam)."""

from __future__ import annotations

import pytest
from correction_mouse import Mouse
from test_correction_segments_tk import _add_marks, _saved_mark, correction  # noqa: F401  (fixture)

from korrektor.adapters.gui.main_window_constants import CORRECTION_STEP_RESULTS
from korrektor.adapters.gui.main_window_correction_look import FONT_SLOT, typed_size
from korrektor.adapters.gui import main_window_correction_look as look_module
from korrektor.core.domain.models import PdfAnnotation
from korrektor.core.domain.text_fonts import STANDARD_TEXT_FONT, TEXT_FONTS


@pytest.fixture
def window(correction, monkeypatch):  # noqa: F811
    """The shared window with the pointer nowhere near; font and size are as before afterwards."""
    monkeypatch.setattr(type(correction.tk_root), "winfo_pointerxy", lambda _self: (0, 0))
    size = correction._default_annotation_font_size
    yield correction
    correction._tool_bar.close_drawer()
    correction._mark_selection.clear()
    correction._choose_text_font(STANDARD_TEXT_FONT)
    correction._choose_mark_size(size)


def _mark(name: str, kind: str = "text", content: str = "Gut", **fields) -> PdfAnnotation:
    return PdfAnnotation(name, "Anna.pdf", 1, kind, content, "#d62828", 200, 170, task_code="1A", region_id="sup", **{"font_size": 20.0} | fields)


def _select(window, *names: str) -> None:
    window._mark_selection.select(*names)
    window._render_correction_annotations()


def _click(window, key: str) -> None:
    window._tool_bar.open_drawer(FONT_SLOT)
    window._tool_bar._drawers.floating.tile(key).invoke()


def _steps(window) -> int:
    return len(window.deps.undo_history._undo_stack)


def _shown(window) -> tuple[str, str | None, str | None]:
    """The bar's place, the highlighted font and the highlighted size."""
    model = window._tool_bar_model
    return window._font_slot_face().text, model.selected("text_font"), model.selected("mark_size")


def test_a_font_goes_to_the_selected_texts_and_to_new_ones_in_one_step(window):
    _add_marks(window, _mark("t"), _mark("s", "symbol", "✓"))
    _select(window, "t", "s")
    steps = _steps(window)
    _click(window, "text_font:georgia")
    assert (_saved_mark(window, "t").text_font, _saved_mark(window, "s").text_font) == ("georgia", "")
    assert _steps(window) == steps + 1
    assert window.deps.settings_repository.load().default_annotation_text_font == "georgia"

    window._set_correction_marker_tool("text")
    Mouse(window).click((140.0, 230.0))
    window._mark_text_editor.field.set("Neu")
    window._mark_text_editor.commit()
    window._set_correction_marker_tool("check")
    Mouse(window).click((30.0, 230.0))
    assert [mark.text_font for mark in window._current_exam.pdf_annotations[-2:]] == ["georgia", ""]


def test_a_size_goes_to_every_selected_mark_and_is_the_setting(window):
    _add_marks(window, _mark("t"), _mark("s", "symbol", "✓"))
    _select(window, "t", "s")
    steps = _steps(window)
    _click(window, "mark_size:24")
    assert [_saved_mark(window, name).font_size for name in "ts"] == [24.0, 24.0] and _steps(window) == steps + 1
    assert window.deps.settings_repository.load().default_annotation_pdf_font_size == 24.0
    assert window._settings_dialog_values()["default_annotation_pdf_font_size"] == "24"
    _click(window, "mark_size:24")
    assert _steps(window) == steps + 1  # nothing changed, nothing to take back


def test_the_place_shows_the_selection_and_nothing_where_it_differs(window):
    window._choose_mark_size(14.0)
    assert _shown(window) == ("Aa 14", "text_font:", "mark_size:14")
    _add_marks(window, _mark("a", font_size=18.0, text_font="arial"), _mark("b", font_size=10.5, text_font="times"))
    _select(window, "a")
    assert _shown(window) == ("Aa 18", "text_font:arial", "mark_size:18")
    _select(window, "b")
    assert _shown(window) == ("Aa 10,5", "text_font:times", None)
    _select(window, "a", "b")
    assert _shown(window) == ("Aa", None, None)
    _select(window)
    assert _shown(window) == ("Aa 14", "text_font:", "mark_size:14")


def test_a_font_chosen_while_typing_takes_over_the_text(window):
    window._set_correction_marker_tool("text")
    Mouse(window).click((140.0, 130.0))
    window._mark_text_editor.field.set("Einheit")
    _click(window, "text_font:times")
    typed = window._current_exam.pdf_annotations[-1]
    assert (typed.content, typed.text_font) == ("Einheit", "times") and not window._mark_text_editor.is_open


def test_a_typed_size_is_taken_with_enter_or_refused_with_a_reason(window):
    window._tool_bar.open_drawer(FONT_SLOT)
    window._mark_size_var.set("16,5")
    window._on_size_typed()
    assert window._default_annotation_font_size == 16.5 and window._tool_bar.open_drawer_slot is None
    window._tool_bar.open_drawer(FONT_SLOT)
    window._mark_size_var.set("200")
    window._on_size_typed()
    assert window._default_annotation_font_size == 16.5 and "8 bis 96" in window._status_var.get()
    assert window._tool_bar.open_drawer_slot == FONT_SLOT
    window._leave_size_field()
    assert window._mark_size_var.get() == "16,5"
    assert [typed_size(text) for text in ("8", " 96 ", "7,9", "", "nan", "groß")] == [8.0, 96.0, None, None, None, None]


def test_an_inserted_value_gets_the_font_too(window):
    window._choose_text_font("comic")
    window._switch_correction_step(CORRECTION_STEP_RESULTS)
    assert FONT_SLOT in {slot.key for slot in window._tool_bar_model.slots}
    look = window._new_mark_look(look_module.MarkKind.TEXT)
    assert (look["text_font"], look["font_size"]) == ("comic", window._default_annotation_font_size)


def test_a_font_that_is_not_installed_is_refused(window, monkeypatch):
    monkeypatch.setattr(look_module, "has_text_font", lambda key: key != "ink_free")
    _click(window, "text_font:ink_free")
    assert window._new_text_font == STANDARD_TEXT_FONT and "nicht installiert" in window._status_var.get()
    assert window._tool_bar_model.selected("text_font") == "text_font:"


def test_the_drawer_has_every_font_and_the_place_is_no_wider_than_the_others(window):
    window._tool_bar.open_drawer(FONT_SLOT)
    body = window._tool_bar._drawers.floating
    assert all(str(body.tile(f"text_font:{key}").cget("image")) for key in TEXT_FONTS)
    window._choose_mark_size(14.0)
    window.tk_root.update_idletasks()
    print("Breite", window._tool_bar.tile(FONT_SLOT).winfo_reqwidth(), window._tool_bar.tile("check").winfo_reqwidth())
    assert window._tool_bar.tile(FONT_SLOT).winfo_reqwidth() <= window._tool_bar.tile("check").winfo_reqwidth()
