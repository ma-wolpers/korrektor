"""The drawer of "Rückgängig": which steps it lists, and going back several at once (synthetic exam, shared window)."""

from __future__ import annotations

import pytest
from correction_mouse import Mouse
from test_correction_navigation_tk import _pick
from test_correction_segments_tk import correction  # noqa: F401  (fixture)
from tk_test_support import settle

from korrektor.adapters.gui import ui_intent_controller_history
from korrektor.adapters.undo import HistoryAction

FIRST, SECOND = (60.0, 60.0), (60.0, 160.0)


@pytest.fixture
def steps(correction, monkeypatch):  # noqa: F811
    """A tick for Anna and one for Ben, points for Ben; Ben is shown and the pointer is nowhere near."""
    window = correction
    monkeypatch.setattr(type(window.tk_root), "winfo_pointerxy", lambda _self: (0, 0))
    window.deps.undo_history.discard(lambda _step: True)
    window._set_correction_marker_tool("check")
    Mouse(window).click(FIRST)
    _pick(window._correction_student_dropdown, "ben")
    Mouse(window).click(SECOND)
    window._correction_points_var.set("2")
    window._save_current_correction_score()
    yield window
    window._tool_bar_model.pin(None)
    window._tool_bar.refresh()


def _lines(window) -> list[str]:
    return [str(button.cget("text")) for button in window._history_rows.buttons]


def _marks(window) -> int:
    return len(window._current_exam.pdf_annotations)


def test_the_drawer_lists_the_newest_steps_with_their_places(steps):
    steps._tool_bar.open_drawer("undo")
    assert _lines(steps) == ["Punkte gesetzt (Ben, 1A)", "Markierung gesetzt (Ben, 1A)", "Markierung gesetzt (Anna, 1A)"]


def test_a_click_takes_back_everything_up_to_that_step_and_goes_there_once(steps, monkeypatch):
    drawn = []
    real = steps.refresh_exam_content_in_place
    monkeypatch.setattr(steps, "refresh_exam_content_in_place", lambda: (drawn.append(1), real()))
    steps._tool_bar.open_drawer("undo")
    steps._history_rows.buttons[2].invoke()
    settle(steps)
    assert (_marks(steps), steps._correction_points_var.get(), len(drawn)) == (0, "", 1)
    assert steps._current_correction_student().student_id == "anna" and steps._tool_bar.open_drawer_slot is None
    assert steps._status_var.get() == "Rückgängig: 3 Schritte, zuletzt Markierung gesetzt (Anna, 1A)"
    for _ in range(3):
        assert steps._controller.redo()
    assert _marks(steps) == 2 and not steps._controller.can_redo()


def test_it_stops_where_a_step_fails_and_shows_what_was_done(steps, monkeypatch):
    told = []
    monkeypatch.setattr(ui_intent_controller_history.messagebox, "showerror", lambda title, text: told.append(text))
    target = steps._controller.undoable_steps()[2][0]

    def refuse() -> None:
        raise OSError("gesperrt")

    monkeypatch.setattr(steps._controller.undoable_steps()[1][0], "undo", refuse)
    assert not steps._controller.undo_through(target)
    assert told == ["gesperrt"] and _marks(steps) == 2 and steps._correction_points_var.get() == ""
    assert steps._status_var.get() == "Rückgängig: Punkte gesetzt (Ben, 1A)"


def test_a_declined_question_stops_it_too(steps, monkeypatch):
    monkeypatch.setattr(ui_intent_controller_history.messagebox, "askyesno", lambda *_args: False)
    newest, target = (step for step, _text in steps._controller.undoable_steps(2))
    newest.confirm_text = "Wirklich?"
    assert not steps._controller.undo_through(target)
    assert _marks(steps) == 2 and steps._controller.undoable_steps(1)[0][0] is newest


def test_the_list_ends_before_steps_outside_of_the_open_exam(steps):
    history = steps.deps.undo_history
    newest = history.newest()
    history.discard(lambda _step: True)
    history.push(HistoryAction("Klausur angelegt", lambda: None, lambda: None, context="lifecycle"))
    for step in reversed(newest):
        history.push(step)
    assert [step for step, _text in steps._controller.undoable_steps()] == newest
    assert not steps._controller.undo_through(history.newest()[-1]) and len(history.newest()) == 4


def test_the_pinned_list_is_short_and_follows_every_step(steps):
    steps._tool_bar_model.pin("undo")
    steps._tool_bar.refresh()
    steps._correction_points_var.set("1")
    steps._save_current_correction_score()
    settle(steps)
    assert len(_lines(steps)) == 3 and _lines(steps)[:2] == ["Punkte gesetzt (Ben, 1A)"] * 2
    steps._controller.undo()
    settle(steps)
    assert _lines(steps)[1] == "Markierung gesetzt (Ben, 1A)"


def test_a_right_click_on_the_button_opens_the_list_and_a_click_only_takes_back_one_step(steps):
    steps._tool_bar.tile("undo").invoke()
    assert steps._tool_bar.open_drawer_slot is None and steps._correction_points_var.get() == "" and _marks(steps) == 2
    steps._show_tool_bar_menu("undo", None)
    assert steps._tool_bar.open_drawer_slot == "undo"
