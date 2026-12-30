"""Correction keyboard: symbol letters, digits, Space/Ctrl+Space, arrows - and nothing of it in the comment field."""

from __future__ import annotations

import pytest
from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from tk_test_support import FOCUS_ONLY

from korrektor.adapters.gui.main_window_correction_form import typed_points
from korrektor.core.domain.mark_tools import TOOLS
from bw_gui.testing.keys import press_key

SHIFT, CAPS_LOCK, CONTROL = 0x1, 0x2, 0x4


def _press(widget, char: str, state: int = 0) -> bool:
    """A printable key as Tk reports it (keysym = char for letters/digits)."""
    return press_key(widget, char, char=char, state=state)


def test_no_shortcut_conflicts(correction):
    assert correction._runtime_shortcuts.find_conflicts() == []


@pytest.mark.parametrize("tool", TOOLS, ids=lambda tool: tool.key)
def test_every_letter_chooses_its_tool_on_the_canvas(correction, tool):
    window = correction
    window._set_correction_marker_tool("check" if tool.key != "check" else "wrong")
    state = SHIFT if tool.shortcut.isupper() else 0
    assert _press(window._correction_canvas, tool.shortcut.lower() if state else tool.shortcut, state)
    assert window._correction_tool is tool and window._status_var.get() == f"Werkzeug: {tool.label}"


def test_t_and_shift_t_differ_and_caps_lock_does_not_count(correction):
    window = correction
    canvas = window._correction_canvas
    assert _press(canvas, "T", SHIFT) and window._correction_tool.key == "swap_v"
    assert _press(canvas, "t") and window._correction_tool.key == "swap_h"
    window._set_correction_marker_tool("check")
    assert _press(canvas, "T", CAPS_LOCK) and window._correction_tool.key == "swap_h"


def test_letters_in_the_points_field_choose_the_symbol_and_are_not_typed(correction):
    window = correction
    window._correction_points_var.set("1")
    assert _press(window._correction_points_entry, "f")
    assert window._correction_tool.key == "wrong"
    assert window._correction_points_var.get() == "1"


def test_digit_outside_a_field_starts_a_new_points_value(correction):
    window = correction
    window._correction_points_var.set("1,5")  # task 1A allows at most 2 points
    assert _press(window._correction_canvas, "2")
    assert window._correction_points_var.get() == "2"


def test_nothing_fires_in_the_note_field(correction, monkeypatch):
    window = correction
    clicks = []
    monkeypatch.setattr(window._correction_finished_check, "invoke", lambda: clicks.append("finished"))
    monkeypatch.setattr(window._correction_finished_all_check, "invoke", lambda: clicks.append("all"))
    window._set_correction_marker_tool("check")
    window._correction_points_var.set("1")
    note = window._correction_note.field.text

    assert not _press(note, "f")
    assert not _press(note, "5")
    assert not press_key(note, "space", char=" ")
    assert not press_key(note, "space", char=" ", state=CONTROL)
    assert window._correction_tool.key == "check"
    assert window._correction_points_var.get() == "1"
    assert clicks == []


def test_space_toggles_finished_and_ctrl_space_toggles_all(correction, monkeypatch):
    window = correction
    clicks = []
    monkeypatch.setattr(window._correction_finished_check, "invoke", lambda: clicks.append("finished"))
    monkeypatch.setattr(window._correction_finished_all_check, "invoke", lambda: clicks.append("all"))
    window._correction_finished_check.configure(state="normal")
    window._correction_finished_all_check.configure(state="normal")

    assert press_key(window._correction_canvas, "space", char=" ")
    assert press_key(window._correction_points_entry, "space", char=" ")
    assert press_key(window._correction_canvas, "space", char=" ", state=CONTROL)
    assert press_key(window._correction_points_entry, "space", char=" ", state=CONTROL | SHIFT)
    assert clicks == ["finished", "finished", "all", "all"]


def _record_switch_clicks(window, monkeypatch) -> list[str]:
    clicks: list[str] = []
    monkeypatch.setattr(window._correction_finished_check, "invoke", lambda: clicks.append("finished"))
    monkeypatch.setattr(window._correction_finished_all_check, "invoke", lambda: clicks.append("all"))
    window._correction_finished_check.configure(state="normal")
    window._correction_finished_all_check.configure(state="normal")
    return clicks


@pytest.mark.parametrize("focused", ["_correction_finished_check", "_correction_finished_all_check"])
def test_ctrl_space_on_a_focused_fertig_switch_is_the_all_shortcut(correction, monkeypatch, focused):
    """Ctrl+Space reaches the app shortcut on a focused switch (bw-gui toggles react to plain Space only);
    plain Space stays with the focused switch itself (native activation, not the app binder)."""
    window = correction
    clicks = _record_switch_clicks(window, monkeypatch)
    switch = getattr(window, focused)
    assert press_key(switch, "space", char=" ", state=CONTROL)
    assert not press_key(switch, "space", char=" ")
    assert clicks == ["all"]


def test_ctrl_space_does_nothing_when_the_all_switch_is_locked(correction, monkeypatch):
    window = correction
    clicks = _record_switch_clicks(window, monkeypatch)
    window._correction_finished_all_check.configure(state="disabled")
    assert press_key(window._correction_finished_check, "space", char=" ", state=CONTROL)
    assert clicks == []


def test_space_and_ctrl_space_on_an_ordinary_focused_button_stay_native(correction, monkeypatch):
    """Tk activates a focused ttk.Button on Space and on Ctrl+Space; the app shortcuts step aside."""
    window = correction
    clicks = _record_switch_clicks(window, monkeypatch)
    button = window._tool_bar.tile("check")
    assert not press_key(button, "space", char=" ")
    assert not press_key(button, "space", char=" ", state=CONTROL)
    assert clicks == []


def test_locked_points_field_puts_the_focus_on_the_preview_not_on_the_switch(correction, monkeypatch):
    window = correction
    focused: list[str] = []
    monkeypatch.setattr(window._correction_canvas, "focus_set", lambda: focused.append("canvas"))
    monkeypatch.setattr(window._correction_finished_check, "focus_set", lambda: focused.append("switch"))
    window._correction_points_entry.configure(state="disabled")
    try:
        window._focus_first_input_field()
    finally:
        window._correction_points_entry.configure(state="normal")
    assert focused == ["canvas"]


@FOCUS_ONLY
def test_real_ctrl_space_with_focus_on_the_fertig_switch_toggles_only_all(correction, monkeypatch):
    """End to end with real Tk events: the native switch binding and the app shortcut together."""
    window = correction
    switch = window._correction_finished_check
    window.root.deiconify()
    window.root.update()
    # Move the focus first and let its side effects settle: leaving the points field
    # saves and refreshes the completion controls (locks "alle", rewrites the variable).
    switch.focus_force()
    window.root.update()
    if window.root.focus_get() is not switch:
        pytest.skip("no OS keyboard focus available")
    clicks = _record_switch_clicks(window, monkeypatch)
    # Tk's native activation flips the switch's display variable (it never calls the
    # monkeypatched Python `invoke`), so a native toggle shows up as "native-finished".
    trace = switch._display.trace_add("write", lambda *_: clicks.append("native-finished"))
    try:
        switch.event_generate("<Control-Key-space>", when="now")
        window.root.update()
    finally:
        switch._display.trace_remove("write", trace)
    assert clicks == ["all"]


@pytest.mark.parametrize("handler", ["_on_left_key", "_on_right_key", "_on_up_key", "_on_down_key", "_on_ctrl_up_key", "_on_ctrl_down_key"])
def test_arrows_stay_in_the_note_field_but_navigate_from_the_points_field(correction, monkeypatch, handler):
    window = correction
    start = (window._correction_cursor, window._selected_correction_task()[0])
    text = window._correction_note.field.text
    monkeypatch.setattr(window.root, "focus_get", lambda: text)
    monkeypatch.setattr(text, "focus_get", lambda: text)
    getattr(window, handler)(None)
    assert (window._correction_cursor, window._selected_correction_task()[0]) == start

    monkeypatch.setattr(window.root, "focus_get", lambda: window._correction_points_entry)
    monkeypatch.setattr(text, "focus_get", lambda: window._correction_points_entry)
    getattr(window, handler)(None)
    assert (window._correction_cursor, window._selected_correction_task()[0]) != start


@pytest.mark.parametrize("focused", ["_correction_points_entry", "_correction_canvas"])
def test_arrows_select_the_points_of_the_next_person_so_digits_replace_them(correction, focused):
    """Every switch by arrow key ends with the whole value selected, wherever the focus was before."""
    window = correction
    for student in window._current_exam.students:
        for code in ("1A", "1B"):
            window._controller.save_score_immediate(
                exam=window._current_exam, student_id=student.student_id, task_code=code, points_text="1", max_points_text="1")
    window._refresh_correction_task_meta(load_saved_points=True)
    entry = window._correction_points_entry
    for key in ("Right", "Left", "Down", "Up"):
        before = (window._correction_cursor, window._correction_task_code)
        getattr(window, focused).focus_set()
        entry.selection_clear()
        press_key(getattr(window, focused), key)
        window.update()
        assert (window._correction_cursor, window._correction_task_code) != before
        assert entry.get() == "1" and entry.selection_get() == "1"


@pytest.mark.parametrize(("stored", "shown"), [("2.00", "2"), ("10.00", "10"), ("0.00", "0"), ("1.50", "1,5"), ("0.25", "0,25"), ("", ""), ("?", "?")])
def test_stored_points_are_shown_as_typed(stored, shown):
    assert typed_points(stored) == shown


@pytest.mark.parametrize("handler", ["_on_correction_points_commit", "_on_correction_points_escape"])
def test_rejected_points_report_one_error_and_keep_the_field(correction, monkeypatch, handler):
    """Too many points: one message, although the dialog steals the field's focus; Enter/Escape stay in the field.

    The fake dialog fires the field's <FocusOut> like the real modal one (Tk
    keeps serving events while it is open); before the fix that nested focus
    loss saved again and stacked the message, and ``focus_set`` afterwards
    repeated it once more.
    """
    from korrektor.adapters.gui import dialog_services

    window = correction
    entry = window._correction_points_entry
    errors: list[str] = []

    def fake_showerror(title, text, **_):
        errors.append(text)
        entry.event_generate("<FocusOut>")
        window.update()

    monkeypatch.setattr(dialog_services.messagebox, "showerror", fake_showerror)
    focus_calls: list[bool] = []
    monkeypatch.setattr(window.root, "focus_set", lambda: focus_calls.append(True))
    window._correction_points_var.set("5")  # task 1A allows at most 2 points

    getattr(window, handler)(None)
    window.update()
    assert len(errors) == 1 and focus_calls == []

    errors.clear()
    entry.event_generate("<FocusOut>")  # leaving the field
    window.update()
    assert len(errors) == 1 and not window._correction_score_guard.running


def _saved_points(window) -> str:
    """What the score CSV holds for the shown person and task ("" = unscored)."""
    student = window._current_correction_student()
    code, _max = window._selected_correction_task()
    return window._controller.load_saved_points(exam=window._current_exam, student_id=student.student_id, task_code=code) or ""


def test_plus_gives_full_points_and_minus_zero_in_one_undo_step_each_never_finished(correction):
    """Stufe 2.11: + and - save at once (task 1A has 2 points), Strg+Z takes each back, "Fertig" stays off."""
    window = correction
    assert _saved_points(window) == ""
    assert _press(window._correction_canvas, "+")
    assert typed_points(_saved_points(window)) == "2" and window._correction_points_var.get() == "2"
    assert not window._is_current_person_area_finished()

    assert _press(window._correction_points_entry, "-")  # in the field the key is no text either
    assert typed_points(_saved_points(window)) == "0" and window._correction_points_var.get() == "0"

    window._controller.undo()
    window.update()
    assert typed_points(_saved_points(window)) == "2"
    window._controller.undo()
    window.update()
    assert _saved_points(window) == ""


def test_plus_and_minus_save_nothing_while_the_person_is_finished(correction):
    window = correction
    assert _press(window._correction_canvas, "-")
    window._correction_finished_check.invoke()
    window.update()
    assert _press(window._correction_canvas, "+")
    assert typed_points(_saved_points(window)) == "0" and "gesperrt" in window._status_var.get()


def test_plus_and_minus_are_typed_in_the_note_field(correction):
    window = correction
    assert not _press(window._correction_note.field.text, "+")
    assert _saved_points(window) == ""
